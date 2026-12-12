# Projets clients : séparer front, back et BDD

**Pour :** les devs (backend, CLI, deploy-agent). **Statut :** à valider ensemble.
Les points marqués **[Infra]** sont pris en charge par l'infra : rien à faire de
votre côté. Détail technique et schémas :
[architecture-projets-clients.md](architecture-projets-clients.md).

## Le cadre

- On **garde l'architecture actuelle** : l'agent build et fait tourner l'app sur
  place, pour la vitesse des previews. Pas de passage au modèle « une image par
  commit », pas de sidecar.
- Ce qui change : le front, le back et la BDD tournent dans des **pods séparés**
  du namespace `p-<id>`.
- La consommation en plus est **assumée** : environ +115 à +185 Mi par projet,
  soit le socle agent, PM2 et nginx répété dans chaque pod. Les apps elles-mêmes
  ne consomment pas plus.
- Le projet n'est pas en prod : **aucune compatibilité à garder**. Les contrats
  (values, API de l'agent, `.devver.yaml`) peuvent changer librement.

## Aujourd'hui → demain

```
AUJOURD'HUI                                   DEMAIN
p-<id>                                        p-<id>   [Infra] quota + règles réseau
└─ pod deploy-agent                           ├─ pod git        (sshd, dépôts)
   ├─ sshd + dépôts git                       ├─ pod agent-web  (PM2 : web × branches)
   ├─ agent :8080                             ├─ pod agent-api  (PM2 : api × branches)
   ├─ nginx :80                               └─ BDD (inchangées)
   └─ PM2 : web + api × branches
└─ BDD (déjà séparées)
```

## Les 3 sujets à trancher avec vous

### 1. Monorepo (CLI + backend)

Aujourd'hui, un `.devver.yaml` cloud qui définit `web` **et** `api` est refusé :
la CLI envoie toute la section `services`, et le backend en exige exactement un
(`@ExactlyOneService`). L'agent, lui, sait déjà gérer un `root` par service.

**À faire :** la CLI accepte plusieurs services et envoie **un déploiement par
service**. Le backend garde un service par appel.

### 2. Où pousser le git (deploy-agent)

Les dépôts sont aujourd'hui dans le pod unique. Avec plusieurs pods, il faut un
seul endroit qui les reçoit.

| Option | Principe | Pour | Contre |
|---|---|---|---|
| **A. Pod git, fetch réseau** (reco infra) | le pod git garde les dépôts ; les pods de service font `git fetch` sur le réseau interne (git daemon en lecture seule) | pas de volume partagé ; simple à filtrer en réseau | un service git à exposer dans le pod git |
| B. Pod git + volume partagé (RWX) | les pods de service lisent `/repos` directement sur le NFS | pas de protocole à ajouter | dépend du NFS en RWX : verrous, performances |
| C. Pas de pod git | sshd dans `agent-api` ; `agent-web` fait son fetch depuis lui | un pod de moins | le web dépend de l'api ; si l'api redémarre, plus de push |
| D. Un serveur git central (tous les projets) | comme les plateformes du marché | rien dans les namespaces | chantier plus gros : stockage multi-clients, droits |

Option écartée : le git-gateway qui pousse vers chaque pod (les copies finissent
par diverger).

Dans les options A et B, le pod git garde le nom de Service `deploy-agent`.
**[Infra]** Le git-gateway ne change donc pas. Pour un monorepo, un seul push
sert le web et l'api.

**À faire (agent) :** deux modes.
- **Mode git** : sshd et dépôts, sans PM2.
- **Mode service** (`DEVVER_SERVICE=web|api`) : récupère le commit depuis le pod
  git (option A) ou depuis `/repos` (option B), puis fait son build habituel.

Question pour vous : les routes `/databases` restent-elles dans le pod git, ou
passent-elles au backend ? Si elles passent au backend, le pod git devient
minimal (environ 10 Mi).

### 3. Le backend parle à plusieurs agents

**À faire :**
- `agentUrl(projectId, service)` → `agent-<service>.p-<id>:8080`. Les routes
  `/repos` (et `/databases`, selon la réponse ci-dessus) restent sur `deploy-agent`.
- Écrire dans les values du projet la liste des `services`, le **quota** et le
  **profil** de chaque service (voir plus bas).
- **Lien front → back** : au déploiement du web de la branche B, injecter l'URL
  du dernier api prêt sur B (sinon celui de `main`) dans `API_URL`, ou
  l'équivalent au build. Le lien est figé, comme le font déjà les `bindings` en
  local.

## Ce que l'infra prend en charge [Infra]

| Sujet | Ce qu'on fait | Ce dont on a besoin de vous |
|---|---|---|
| Charts | un pod par service, pod git, PVC, IngressRoute par service (`*--web--<id>`, `*--api--<id>`) | la liste `services` dans les values |
| Quota | `ResourceQuota` sur `p-<id>` = **ce que le client paie** (enveloppe globale, BDD comprises) ; `LimitRange` pour que chaque conteneur ait des valeurs par défaut | la valeur du quota dans les values |
| Profils | des **profils** (ex. `s`, `m`, `l`) traduits en requests/limits par le chart ; on les ajuste selon la consommation réelle | le nom du profil par service dans les values |
| Réseau | règles par rôle : web ← Traefik ; api ← Traefik + web ; BDD ← api + agent + backend ; egress limité à DNS, Internet et backend | rien : le chart pose les labels de rôle |
| BDD et réseau | le port de chaque base est nommé `db`, donc **une seule règle** pour mongo, postgres et valkey | rien : le type de base est déjà dans les values que vous écrivez |
| Capacité | suivi des nœuds de devver-dev ; ajustement des profils | — |

### Point à voir ensemble : la RAM des BDD

La taille de chaque base vient du **catalogue du backend**
(`database-catalog.ts`). Pour une base, la RAM réservée est égale à la RAM
maximale : c'est voulu, pour que la base ne soit jamais expulsée d'un nœud
chargé. Pour réserver moins de RAM au démarrage, il faut soit modifier ce
catalogue, soit passer la taille des BDD en profils gérés par l'infra.

Réserver moins que le maximum a un prix : en cas de manque de RAM sur un nœud,
Kubernetes peut alors expulser la base.

## Récap des tâches

| Qui | Tâche |
|---|---|
| CLI | plusieurs `services` dans le `.devver.yaml`, un déploiement par service |
| Backend | `agentUrl` par service ; `services`, quota et profils dans les values ; lien front → back |
| Agent | mode git et mode service ; fetch depuis le pod git |
| **[Infra]** | charts, quota, profils, réseau, git-gateway inchangé, capacité |
| Ensemble | option git (A/B/C) ; `/databases` dans l'agent ou le backend ; RAM des BDD |

## Prolongements (plus tard, hors de ce lot)

- **Mettre en veille les previews inactives.** Kubernetes ne peut pas éteindre
  une seule branche, puisque toutes les branches d'un service tournent dans le
  même pod. En revanche, **l'agent peut le faire lui-même** : il a déjà
  `POST /deployments/:id/stop` et `/start`. Il resterait à arrêter le process
  après N minutes sans trafic, puis à le relancer à la première requête (nginx
  renvoie vers l'agent, qui redémarre le process). Il faut accepter un démarrage
  à froid de quelques secondes.
- **Une BDD par branche** : une base logique par branche dans la même instance.
- Plus de deux services (worker, cron).
