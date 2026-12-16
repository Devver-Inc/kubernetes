# Projets clients : séparer front, back et BDD

**Pour :** l'équipe Devver (infra, backend, CLI, deploy-agent).
**Statut :** document du 12/12/2026, en partie dépassé. La proposition à jour est
[projets-clients-etat-des-lieux.md](projets-clients-etat-des-lieux.md) ; en cas
d'écart (git, services annexes, quota), c'est elle qui fait foi.

Schémas : [diagrams/projets-clients.drawio](diagrams/projets-clients.drawio), avec
trois pages : *Actuel*, *Cible*, *Flux réseau*. Pour l'ouvrir : extension VS Code
« Draw.io Integration » ou app.diagrams.net.

## Objectif

Le front, le back et la BDD d'un projet client doivent tourner dans des pods
séparés :

- **Isolation des ressources.** Un build ou une fuite mémoire du front ne doit
  pas tuer le back.
- **Quota lisible.** Un budget par projet, appliqué au namespace.
- **Flux réseau normalisés par rôle.** Le front n'accède pas à la BDD, et la BDD
  n'accepte que le back.
- Le deploy-agent reste l'interface du backend Devver dans le projet.

## Ce qui existe aujourd'hui

### Déploiement depuis la CLI

1. `devver deploy` (cloud) lit `.devver.yaml` : `project`, `services: { web?, api? }`,
   `env`, `databases`. Le champ `databases` est accepté mais n'est utilisé nulle part
   ([cli `infra/config/index.ts`](https://github.com/Devver-Inc/cli/blob/main/packages/cli/src/infra/config/index.ts#L24-L31)).
2. La CLI fait `git push` vers le **git-gateway**, qui transmet à
   `deploy-agent.p-{projectId}:22` ([git-gateway/values.yaml](../git-gateway/values.yaml), `upstreamTemplate`).
3. La CLI appelle le backend `POST deployments` avec `{ repo, branch, commit, service, env, dbLinks }`
   ([cli `deploy.ts`](https://github.com/Devver-Inc/cli/blob/main/packages/cli/src/cli/commands/deploy.ts#L141-L191)).
   Le backend exige **un seul service** par déploiement (`@ExactlyOneService`,
   [create-deployment.dto.ts](https://github.com/Devver-Inc/backend-service/blob/main/src/deploy-agent/_utils/dto/requests/create-deployment.dto.ts#L111-L115)).
   Conséquence : un `.devver.yaml` cloud qui définit à la fois `web` et `api` est
   refusé.
4. Le backend appelle l'agent sur `PUT /deployments/:id`, à l'adresse unique
   `deploy-agent.p-<id>:8080` (`agentUrl(projectId)`,
   [project-keys.function.ts](https://github.com/Devver-Inc/backend-service/blob/main/src/_utils/functions/project-keys.function.ts#L6-L7)).
   L'URL de preview a la forme `<branch>--<service>--<projectId>.<previewDomain>`
   ([branch-host.function.ts](https://github.com/Devver-Inc/backend-service/blob/main/src/deploy-agent/_utils/functions/branch-host.function.ts)).

La composition multi-services (`app`, `depends_on`, `bindings`) n'existe que pour
les serveurs locaux. Le cloud la refuse
([cli docs/service-composition.md](https://github.com/Devver-Inc/cli/blob/main/docs/service-composition.md)).

### Le deploy-agent est le runtime

Il y a un pod par projet ([helm-chart-deployment-template](../helm-chart-deployment-template/))
avec un seul conteneur ([deploy-agent README](https://github.com/Devver-Inc/deploy-agent/blob/main/README.md)) :

| Composant | Rôle |
|---|---|
| sshd :22 | reçoit les `git push` (dépôts bare dans `/app/repos`) |
| agent :8080 | API pour le backend : déploiements, `/repos`, `/databases` |
| PM2 | **un process par déploiement (branche × service)** : checkout, install, build, start |
| nginx :80 | `map $host → port` pour les previews |

Le front et le back sont donc déjà des process séparés, mais ils partagent le
même conteneur, les mêmes limites (ex. 1Gi / 2Gi) et le même PVC (`/app`, `/root`, RWO).

### Les BDD sont déjà séparées

- Le backend choisit l'image, les ports et les ressources dans son catalogue
  ([database-catalog.ts](https://github.com/Devver-Inc/backend-service/blob/main/src/projects/database-catalog.ts) :
  mongo, postgres, valkey en tailles s/m/l). Il écrit ensuite
  `p-<id>/services/<moteur>/values.yaml`.
- L'appset `client-services` déploie un StatefulSet par base avec
  [helm-chart-service-template](../helm-chart-service-template/). Il y a au plus
  une instance par moteur et par projet (chemin Vault `clients/p-<id>/<moteur>`).
  La StorageClass est `nfs-<cluster>-clients`, en `reclaimPolicy: Delete`.
- Le port est nommé d'après le moteur (`mongo`, `postgres`, `valkey`).
- La NetworkPolicy de la base accepte **tous les pods du namespace** et le backend.
- Les URL de connexion arrivent dans l'env du déploiement par `dbLinks`.
  L'agent ne garde aucun identifiant de BDD.

### Ce qui manque

- Pas de `ResourceQuota` ni de `LimitRange` sur `p-<id>`.
- NetworkPolicies en Ingress uniquement : aucune restriction en egress pour le
  code client.
- Pas de NetworkPolicy sur les namespaces plateforme (backend, etc.).

## Contraintes qui guident le design

1. **Pas de sidecar possible sans changer de modèle de build.** L'agent installe,
   construit et lance l'app lui-même, à partir des sources. Il n'y a pas d'image
   applicative. Un agent placé dans un conteneur voisin ne peut pas lancer de
   process dans le conteneur de l'app.
2. **Les dépôts git sont dans le pod de l'agent.** Avec plusieurs pods, il faut
   décider qui reçoit le push. Pour un monorepo, front et back ont besoin du même dépôt.
3. **Un seul point d'entrée.** Le backend (`agentUrl`), le git-gateway
   (`upstreamTemplate`) et l'IngressRoute de preview visent tous `deploy-agent`.
4. **Toutes les previews partagent la même BDD.** Une migration lancée depuis
   `feat-x` modifie la base de `main`.
5. **Capacité du cluster.** Sur devver-dev, un Postgres `s` (1536Mi) est déjà
   resté Pending faute de mémoire. La somme des quotas peut dépasser ce que les
   nœuds offrent réellement.

## Décisions proposées

Chaque décision donne une recommandation, puis les alternatives écartées.

### D1. Topologie : un Deployment agent par service

**Recommandation.** Le chart agent produit un Deployment par service déclaré :
`agent-web`, `agent-api` (et plus tard `agent-<service>`).

- Même image deploy-agent, avec `DEVVER_SERVICE=<service>`.
- Chaque runner garde son PM2 (une entrée par branche), son nginx et son PVC de
  travail (RWO).
- Label `devver.app/role: <service>` ; `strategy: Recreate` (voir D6).
- Pas d'agent dans les pods BDD : les images restent les images officielles, et
  l'administration passe déjà par les routes `/databases` avec la connection string.

**Alternatives écartées :**
- *Agent en sidecar et image applicative.* Cela demande de construire de vraies
  images (BuildKit/kaniko, registry par projet). Une fois les images construites,
  Kubernetes gère seul restart, logs et rollout, et l'agent dans le pod n'a plus
  d'utilité. C'est un chantier à part entière, à considérer plus tard.
- *Un pod par déploiement (branche × service).* Trop de pods et de PVC par
  projet, et un quota très difficile à dimensionner.

### D2. Git : un agent « git » léger et un volume `repos` partagé

**Recommandation.** Le Deployment `deploy-agent` reste, en mode git : sshd, routes
`/repos` et `/databases`, environ 64-128Mi.

- Il garde le nom de Service `deploy-agent` : le git-gateway n'a rien à changer.
- `/app/repos` passe sur un PVC NFS **RWX**, monté en lecture-écriture par
  l'agent git et en **lecture seule** par les runners.
- Un runner ne peut pas faire `git worktree add` sur un dépôt en lecture seule. Il
  fait donc `git fetch /repos/<repo>.git <commit>` dans un miroir local, sur son
  propre PVC, puis son worktree habituel.
- Pour un monorepo, un seul push sert web et api.

**Alternatives écartées :**
- *Pousser vers chaque runner* : il faudrait un fan-out dans le git-gateway, et
  les pods risquent de se désynchroniser.
- *Agent « control » qui pilote des runners* : ajoute un niveau d'orchestration
  dont le backend s'occupe déjà.

### D3. Routage backend → agent

`agentUrl(projectId, service)` vise `agent-<service>.p-<id>:8080` pour les
déploiements. Les routes `/repos` et `/databases` restent sur `deploy-agent`.

**Compatibilité :** un projet dont les values n'ont pas de `services` garde le
pod unique actuel. Le backend reconnaît le mode à partir des values qu'il a écrites.

Preview : une IngressRoute par service,
`HostRegexp ^[a-z0-9-]+--<service>--<id>\.<previewDomain>$`. Le host contient
déjà le service.

### D4. Previews et BDD

**Recommandation.**

- Par défaut, une instance par moteur et par projet, comme aujourd'hui.
- En option, par déploiement : une **base logique par branche** dans la même
  instance. Postgres utilise `PUT /databases/postgres/:name`, déjà en place.
  Mongo crée la base à la première écriture : il suffit de changer le nom de base
  dans l'URL.
- Le backend injecte l'URL de la base de la branche dans `dbLinks`.

**Alternative écartée :** une instance par branche. Trop coûteuse en mémoire
(1,5 Gi minimum par Postgres ou Mongo) au vu de la capacité actuelle.

### D5. Binding front → back

Le backend porte en cloud le modèle `bindings` du local. Au déploiement de `web`
pour la branche B, il résout le dernier déploiement prêt de `api` sur B (sinon
sur `main`), puis injecte son URL :

- dans `API_URL`, en runtime, en interne :
  `http://agent-api.p-<id>.svc` avec le Host de preview ;
- dans `VITE_API_URL` ou équivalent, au build : l'URL publique de preview.

La résolution est figée dans le déploiement, comme en local. Sans cela, le front
d'une branche n'a aucun moyen de trouver le back de la même branche.

### D6. Quota au niveau du namespace

**Recommandation.** Le chart agent ajoute un `ResourceQuota` et un `LimitRange`
dans `p-<id>`, avec des valeurs écrites par le backend dans les values :

| Ressource | Valeur |
|---|---|
| `requests/limits.cpu`, `requests/limits.memory` | offre du projet + Σ catalogue des BDD actives + marge d'un pod |
| `requests.storage`, `persistentvolumeclaims` | PVC des runners, `repos` et BDD |
| `pods` | nombre de runners + BDD + marge |

Règles associées :

- Avec un quota cpu/memory, tout pod sans requests/limits est **refusé**. Le
  `LimitRange` donne des valeurs par défaut à tout conteneur.
- `strategy: Recreate` pour les runners : un RollingUpdate double les ressources
  le temps de la bascule et serait bloqué par le quota. Une preview indisponible
  quelques secondes pendant un rollout de l'agent est acceptable, ce qui n'est
  pas le cas d'un pod bloqué en Pending.
- Le quota borne la mémoire mais pas le nombre de branches. Le backend limite le
  nombre de déploiements actifs par service, et l'agent arrête les plus anciens.
- Chaque service a sa part : la répartition web/api se fait par les `resources`
  de chaque Deployment, dans l'enveloppe du quota.

**Alternative écartée :** des resources par Deployment sans quota. Aucun plafond
pour le projet, et les BDD restent hors budget.

### D7. Réseau : flux normalisés par rôle, sans détecter le moteur

**L'infra n'a pas besoin de détecter le type de BDD**, et ne doit pas le faire.
Le moteur est connu au moment où le backend crée la base depuis son catalogue.
Il l'écrit dans les values, avec des labels :

- `devver.app/role: web | api | database | agent-git`
- `devver.app/engine: mongo | postgres | valkey` (pour l'observabilité, pas pour
  les règles)

Le chart service nomme le port `db`, quel que soit le moteur. Une NetworkPolicy
peut viser un port nommé, donc `ports: [{ port: db }]` couvre 5432, 27017 et
6379 avec **une seule règle**. Un nouveau moteur du catalogue n'exige aucun
changement réseau.

L'infra ne lit jamais le `.devver.yaml` : il vient du dépôt du client, on ne lui
fait pas confiance, et il faudrait cloner le dépôt pour le lire.

Matrice cible (page « Flux réseau ») :

| Vers ↓ / Depuis → | Traefik | backend | git-gateway | web | api | agent-git |
|---|---|---|---|---|---|---|
| web :80 | ✅ | | | | | |
| api :80 | ✅ | | | ✅ | | |
| runners :8080 | | ✅ | | | | |
| agent-git :8080 / :22 | | ✅ :8080 | ✅ :22 | | | |
| database :db | | ✅ (tunnel) | | ❌ | ✅ | ✅ (`/databases`) |

Egress (default-deny, puis) :

- tous : DNS (kube-dns :53) ;
- runners : Internet hors RFC1918 et hors CIDR pods/services (npm, pip, API
  tierces), plus les règles du tableau ;
- runners et agent-git : backend `:3000` (reconcile au démarrage,
  `DEVVER_BACKEND_URL`).

À vérifier : les namespaces plateforme (`devver-backend-service`, vault…) n'ont
pas de NetworkPolicy aujourd'hui. L'egress des projets les protège indirectement.

### D8. `.devver.yaml` : déclarer les bases, aligner les services

```yaml
project: <id>
services:
  web: { root: apps/web, build: pnpm build, start: pnpm start, depends: [api] }
  api: { root: apps/api, build: pnpm build, start: node dist/main.js }
databases:
  main: { type: postgres, version: "18", size: s }
```

- `databases` est validé par le backend avec le catalogue (moteur, version,
  taille). Le backend crée la base, puis injecte l'URL dans les services qui la
  référencent.
- `services` accepte plusieurs entrées. La CLI envoie un déploiement par service,
  dans l'ordre de `depends`. Le backend conserve `ExactlyOneService` par appel.
- À terme, le schéma s'aligne sur le modèle `app/service` du local plutôt que
  d'introduire un troisième format.

## Architecture cible

```mermaid
flowchart LR
  dev[CLI] -- git push --> gw[git-gateway]
  dev -- POST deployments --> be[backend]
  be -- values --> repo[(argocd-client-deployment)] --> argo[Argo CD]
  subgraph ns["p-&lt;id&gt; · ResourceQuota · default-deny"]
    git["deploy-agent (git)\nsshd, /repos, /databases"]
    repos[(PVC repos RWX)]
    web["agent-web\nPM2 web × branches"]
    api["agent-api\nPM2 api × branches"]
    db[("StatefulSet BDD\nport db")]
  end
  gw -- :22 --> git --> repos
  web -. fetch ro .-> repos
  api -. fetch ro .-> repos
  be -- :8080 --> web & api & git
  traefik[Traefik] -- :80 --> web & api
  web -- API_URL --> api
  api -- port db --> db
  argo -. sync .-> ns
```

Ressources par namespace `p-<id>` :

| Ressource | Chart | Source des values |
|---|---|---|
| Namespace, ResourceQuota, LimitRange | deployment-template | backend (`quota`) |
| Deployment + Service `deploy-agent` (git) | deployment-template | backend |
| PVC `repos` (RWX) | deployment-template | appset (StorageClass) |
| Deployment + Service + PVC + IngressRoute `agent-<service>` | deployment-template (boucle sur `services`) | backend |
| NetworkPolicies par rôle | deployment-template | fixes |
| StatefulSet + Service + NetworkPolicy par base | service-template | backend (catalogue) |
| SecretStore `vault`, ExternalSecrets | les deux | backend (Vault) |

## Impacts par dépôt

| Dépôt | Changements |
|---|---|
| `kubernetes` | Chart agent : boucle `services`, mode git, PVC `repos` RWX, quota/LimitRange, NetworkPolicies par rôle, IngressRoute par service. Chart service : port `db`, labels, ingress restreint. |
| `backend-service` | `agentUrl(projectId, service)`, values `services`/`quota`, calcul du quota, limite de déploiements actifs, binding web → api, base par branche, `databases` du `.devver.yaml`. |
| `deploy-agent` | `DEVVER_SERVICE` (runner d'un seul service), mode git sans PM2, fetch depuis `/repos` en lecture seule, arrêt des plus vieux déploiements. |
| `cli` | Schéma `.devver.yaml` (`services` multiples, `databases`), un appel par service. |
| `git-gateway` | Aucun : il vise toujours `deploy-agent.p-{id}:22`. |
| `argocd-client-deployment` | Nouvelle forme des values, écrites par le backend. |

## Migration par phases

Chaque phase est indépendante, se teste sur devver-dev et se défait par un revert
du chart (Argo resynchronise).

| Phase | Contenu | Dépôts | Test sur devver-dev | Rollback |
|---|---|---|---|---|
| **P0** | LimitRange + ResourceQuota (valeurs larges par défaut) ; NetworkPolicy egress (DNS, Internet, backend) sur le pod actuel | kubernetes | les 2 projets de test restent Healthy ; `npm install` passe ; un pod sans requests reçoit les valeurs par défaut | revert du chart |
| **P1** | Port `db` et labels sur les BDD ; ingress BDD limité à `role=api`, à l'agent et au backend. Tant que le pod unique existe, il porte `role=api`. | kubernetes, backend (labels) | connexion depuis l'agent OK, depuis un pod de test du namespace refusée | revert |
| **P2** | Split : `deploy-agent` (git) + `agent-<service>` + PVC `repos`, derrière `services` dans les values ; `agentUrl` par service | kubernetes, backend, deploy-agent | nouveau projet de test web + api ; push, deploy des 2 services, previews | values sans `services` : retour au pod unique |
| **P3** | Binding web → api ; base par branche en option ; limite de déploiements actifs | backend, deploy-agent | front `feat-x` appelle le back `feat-x` | feature flag backend |
| **P4** | `.devver.yaml` : `services` multiples, `databases` | cli, backend | `devver deploy` d'un monorepo | ancienne version de la CLI |

Les projets existants (`p-6afed…`, agent figé en 2.1.1) passent en P2 en ajoutant
`services` dans leurs values. Il faut ensuite migrer `/app/repos` vers le PVC
`repos` (une copie, faite par un Job).

## Risques et questions ouvertes

- **Capacité de devver-dev.** Avec deux runners par projet, la mémoire de base
  double (nginx, Bun, PM2 dans chaque runner). Il faut mesurer la consommation à
  vide d'un runner avant de fixer les offres.
- **NFS RWX pour git.** Les `git fetch` sur NFS sont plus lents qu'en local, et il
  faut vérifier que le verrouillage tient lors de pushes concurrents. À mesurer en P2.
- **Marge du quota.** Elle doit couvrir un Recreate et les jobs ponctuels. Trop
  large, elle mène au surengagement du cluster ; trop serrée, elle bloque des pods.
- **Isolation du code client.** Les runners exécutent du code arbitraire, comme
  aujourd'hui. La séparation par service n'est pas une frontière de sécurité
  entre services d'un même projet : la NetworkPolicy en est une, le reste non.
- **À trancher par le produit** : base par branche par défaut ou en option, nombre
  maximum de previews actives par service, services autres que web/api (worker, cron).
