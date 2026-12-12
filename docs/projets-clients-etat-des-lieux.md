# Projets clients : état des lieux et séparation front / back / BDD

**Pour :** les devs (backend, CLI, deploy-agent).
**Statut :** discussion. Côté infra, rien n'est lancé avant votre validation.
Détail technique et schémas : [architecture-projets-clients.md](architecture-projets-clients.md).

Contexte : le projet n'est pas encore en prod et n'a pas d'utilisateurs. Il n'y a
**aucune contrainte de migration ni de compatibilité** : on peut changer les
contrats (values, API agent, `.devver.yaml`) sans prévoir de transition.

## 1. Aujourd'hui

Le design actuel repose sur **un pod par projet, qui contient tout sauf la BDD** :

```
namespace p-<projectId>
├── pod deploy-agent (1 conteneur)
│   ├── sshd        → reçoit les git push (dépôts bare dans /app/repos)
│   ├── agent :8080 → API appelée par le backend
│   ├── nginx :80   → route chaque preview vers son process
│   └── PM2         → un process par déploiement (branche × service)
│                     web@main, api@main, web@feat-x, api@feat-x…
└── StatefulSet par BDD (mongo / postgres / valkey), déjà séparés
```

Le front et le back sont déjà deux **déploiements distincts** (un service par
appel, une URL de preview chacun). En revanche, ils partagent le pod, la RAM,
le CPU et le disque.

### Ce qui marche, ce qui ne marche pas

| Cas | Aujourd'hui |
|---|---|
| Front et back dans deux dépôts séparés | ✅ un `.devver.yaml` par dépôt, avec un service chacun |
| **Monorepo** front + back | ❌ voir ci-dessous |
| BDD séparée, accessible uniquement par le projet | ✅ |
| Le front d'une branche appelle le back de la même branche | ❌ rien ne transmet l'URL |
| Les ressources du front et du back sont isolées | ❌ même pod : un build ou une fuite mémoire touche les deux |
| Quota par projet | ❌ aucun `ResourceQuota` |
| Le code client ne peut pas sortir vers le reste du cluster | ❌ pas de NetworkPolicy en egress |

### Le monorepo

- **Côté agent, c'est déjà prévu** : un dépôt, et un `root` par service
  (`apps/web`, `apps/api`).
- **Côté CLI et backend, c'est bloqué.** La CLI envoie toute la section
  `services` du `.devver.yaml`. Le backend exige exactement un service par
  déploiement (`@ExactlyOneService`). Une config cloud avec `web` **et** `api`
  est donc refusée.
- **À confirmer par vous :** existe-t-il un contournement, par exemple un
  `.devver.yaml` par sous-dossier ?

## 2. Proposition

```
namespace p-<projectId>   + ResourceQuota/LimitRange + NetworkPolicies par rôle
├── pod git (deploy-agent en mode git) → sshd + /repos, volume repos partagé (RWX)
├── pod agent-web  → nginx + agent + PM2 (web × branches), lit /repos
├── pod agent-api  → nginx + agent + PM2 (api × branches), lit /repos
└── StatefulSet par BDD (inchangés, port nommé "db", accès réservé au rôle api)
```

On ne met **pas de sidecar** : l'agent construit et lance l'app lui-même, il
ne peut pas piloter un conteneur voisin.

## 3. Gains et pertes

| | Gagné | Perdu ou coût |
|---|---|---|
| Ressources | front et back isolés : un OOM du front ne tue pas le back ; limites par service | une partie de la RAM réservée reste inutilisée (plus de pods à placer) |
| Quota | un plafond par projet qui compte aussi les BDD | il faut calculer et maintenir le quota (backend) |
| Réseau | le front n'accède plus à la BDD ; egress maîtrisé | plus de règles à maintenir |
| Monorepo | débloqué si la CLI accepte plusieurs services | dépend d'un volume git partagé |
| Opérations | redémarrer ou mettre à jour un service sans toucher l'autre | 3 pods et 4-5 PVC par projet au lieu de 1 et 2 |
| Simplicité | | plus de pièces : pod git, volume partagé, routage par service dans le backend |
| Vitesse des previews | inchangée (même agent, même cache) | un `git fetch` depuis NFS avant chaque build, en plus |

### Consommation, mesurée sur devver-dev

Agent au repos dans un pod (`pm2 jlist`, `kubectl top`) :

| Process | RAM |
|---|---|
| agent (Bun) | 61-64 Mi |
| nginx | 6-7 Mi |
| sshd | 4,4 Mi |
| démon PM2 | non isolé dans la mesure (`ps`), estimé à ~40 Mi |
| chaque app de test | ~60 Mi |
| **pod complet (6 apps)** | **266-323 Mi** |

Projection par projet :

| | Socle fixe |
|---|---|
| Aujourd'hui (1 pod) | ~115 Mi |
| Split avec pod git complet | ~115 × 2 + ~70 ≈ **300 Mi**, soit +185 Mi |
| Split avec pod git minimal (sshd + git, `/databases` passé au backend) | ~115 × 2 + ~10 ≈ **240 Mi**, soit +125 Mi |
| Split sans pod git (sshd dans `agent-api`) | ~230 Mi, soit +115 Mi |

- Les apps elles-mêmes ne consomment pas plus : un process reste un process.
  Le surcoût correspond seulement au **socle répété** : agent, PM2 et nginx,
  dans chaque pod.
- C'est faible devant une BDD (1,5 Gi minimum pour Mongo ou Postgres taille s).
  L'isolation vaut ce prix.
- Le coût le plus réel vient des **réservations** : 3 pods avec chacun ses
  `requests`, plus difficiles à placer qu'un seul gros pod.
- Les nœuds de devver-dev sont aujourd'hui à 52-66 % de mémoire.

## 4. Comment font les plateformes en prod

Heroku, Render, Railway, Fly ou Vercel séparent le **build** du **run** :

1. `git push` arrive sur un service git **central**, pas dans un pod par projet.
2. Un **builder** central (Buildpacks, Nixpacks, BuildKit) produit **une image
   par service et par commit**, poussée dans un registry.
3. Le runtime = **un Deployment par service**, avec seulement l'app dans le
   conteneur. Aucun agent dans le pod : Kubernetes gère restart et logs, un
   contrôleur central gère le reste.
4. Les previews = un déploiement par branche, **mis en veille** (scale to zero)
   quand personne ne les consulte.
5. Les BDD sont gérées par des opérateurs (CloudNativePG, etc.). Certaines
   plateformes proposent même une BDD par branche (Neon).

Le design Devver a fait un autre choix : un agent par projet qui build sur
place, avec un cache `node_modules` en hardlinks. C'est **plus rapide pour les
previews et moins cher** (pas de registry, pas d'image par commit), mais on
obtient moins d'isolation. La proposition ci-dessus est un compromis : elle
garde ce modèle et sépare les services.

Passer au modèle « image par service » est un chantier différent et plus gros
(builder, registry, contrôleur). À envisager si l'isolation devient un
argument commercial.

## 5. Blocages et contraintes

| # | Point | Type | Qui |
|---|---|---|---|
| 1 | `.devver.yaml` cloud limité à un service par config, ce qui bloque le monorepo | Blocage | CLI + backend |
| 2 | Les dépôts git sont dans le pod unique : où pousser ? | Blocage | deploy-agent + infra |
| 3 | `agentUrl(projectId)` : une seule adresse d'agent | Blocage | backend |
| 4 | URL du back de la même branche transmise au front | Contrainte | backend |
| 5 | Toutes les branches partagent la même BDD (risque lors des migrations) | Contrainte | produit + backend |
| 6 | Capacité de devver-dev (un Postgres déjà resté en Pending) | Contrainte | infra |
| 7 | Un quota exige des requests/limits sur tous les pods | Contrainte | infra |

## 6. Prérequis et modifications par domaine

**Produit / équipe**
- Le monorepo est-il un cas à supporter ?
- Une BDD par branche ou partagée ?
- Combien de previews actives au maximum par service ?
- Quelle offre de ressources par projet ?

**CLI**
- Accepter plusieurs `services` dans un `.devver.yaml` ; envoyer un déploiement
  par service.
- Plus tard : une section `databases`.

**Backend**
- `agentUrl(projectId, service)`.
- Écrire `services` et `quota` dans les values.
- Injecter l'URL du back dans le front de la même branche.
- Limiter le nombre de déploiements actifs.
- Option : reprendre les routes `/databases`, ce qui permet un pod git minimal.

**Deploy-agent**
- Un mode « un seul service » (`DEVVER_SERVICE`).
- Un mode « git seul ».
- Récupérer le code depuis le volume partagé `/repos`, au lieu de faire
  `worktree` sur son propre dépôt.

**Infra (`kubernetes`)**
- Charts : un pod par service, le pod git, un PVC RWX, quota et LimitRange,
  NetworkPolicies par rôle, IngressRoute par service.
- Vérifier le RWX sur le NFS.

**git-gateway** : rien, si le pod git garde le nom `deploy-agent`.

## 7. Ce que l'infra peut faire de son côté (en attente de validation)

Les trois premières étapes ne dépendent pas de vous et ne changent rien pour le
backend ni pour l'agent :

1. **Quota** : `LimitRange` et `ResourceQuota` large sur `p-<id>`.
2. **Réseau BDD** : port nommé `db` et label `role=database` dans le chart
   service. L'accès est réservé à l'agent et au backend.
3. **Egress** : tout bloquer par défaut, puis autoriser DNS, Internet et le
   backend.
4. **Prérequis du split** : tester le RWX sur NFS et mesurer un agent par
   service.
5. **Chart multi-pods**, une fois les points 1 à 3 de la section 5 tranchés avec
   vous.

## Questions pour les devs

1. Le monorepo est-il un cas à supporter ? Si oui, êtes-vous d'accord pour que
   la CLI accepte plusieurs services ?
2. Volume git partagé et pod git : cela convient-il à l'agent ? Faut-il un pod
   git complet, ou les routes `/databases` peuvent-elles passer au backend ?
3. Qui porte le lien front → back : le backend à la création du déploiement,
   ou la CLI ?
4. BDD par branche : dans ce lot, ou plus tard ?
