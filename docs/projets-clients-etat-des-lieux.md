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

Deux options :

| Option | Principe | Pour | Contre |
|---|---|---|---|
| **A. Pod git dédié** (reco infra) | un petit pod (sshd + git, environ 10 Mi) garde les dépôts ; les pods web et api récupèrent le code par le réseau interne (`git fetch`, en lecture seule) | isolé ; push toujours disponible, même si un pod de service redémarre | un pod de plus par projet (léger) |
| C. Git dans un pod de service | sshd et dépôts dans **l'api s'il existe, sinon dans le web** (un projet peut n'avoir qu'un des deux) ; l'autre pod récupère le code chez lui | pas de pod en plus | l'un dépend de l'autre ; plus de push si ce pod redémarre (OOM pendant un build, etc.) |

Option écartée : le git-gateway qui pousse vers chaque pod (les copies finissent
par diverger).

**[Infra]** Le pod qui porte le git garde le nom de Service `deploy-agent`, donc
le git-gateway ne change pas. Pour un monorepo, un seul push sert le web et l'api.

**À faire (agent) :**
- Option A : un mode **git** (sshd + dépôts, sans PM2 ni agent Bun) et un mode
  **service** (`DEVVER_SERVICE=web|api`) qui fait `git fetch` du commit depuis
  le pod git, puis son build habituel.
- Option C : un mode **service** ; dans le pod qui porte le git, sshd reste
  actif comme aujourd'hui.

**Gestion des bases : le backend s'en occupe directement.** Les routes agent
`/databases` (lister les bases, créer une base Postgres, changer un mot de passe)
passent dans le backend. Il a déjà l'accès réseau aux BDD **[Infra]**. L'agent
n'a plus rien à faire côté BDD, et le pod git de l'option A reste minimal.

### 3. Le backend parle à plusieurs agents

**À faire :**
- `agentUrl(projectId, service)` → `agent-<service>.p-<id>:8080`. La route
  `/repos` reste sur `deploy-agent` (le pod qui porte le git).
- Reprendre les opérations `/databases` : lister les bases, `CREATE DATABASE`
  Postgres, changer un mot de passe, en se connectant directement à la BDD.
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

### RAM des BDD : passage en profils infra

Aujourd'hui, les ressources de chaque base viennent du **catalogue du backend**
(`database-catalog.ts`), avec une RAM réservée égale à la RAM maximale.

Proposition : le backend écrit seulement la **taille** (`s`, `m`, `l`) dans les
values de la base. Les settings du moteur (cache, `shared_buffers`…) restent
calculés par le backend.

**[Infra]** Le chart traduit la taille en requests/limits, et on ajuste la RAM
réservée selon la consommation réelle, notamment au démarrage. Le risque est
connu : une base qui réserve moins que son maximum peut être expulsée si un
nœud manque de RAM.

**À faire (backend) :** ne plus écrire `resources` pour les BDD, seulement la
taille.

## Récap des tâches

| Qui | Tâche |
|---|---|
| CLI | plusieurs `services` dans le `.devver.yaml`, un déploiement par service |
| Backend | `agentUrl` par service ; `services`, quota et profils dans les values ; lien front → back ; reprise des opérations `/databases` ; taille seule pour les BDD |
| Agent | mode service (+ mode git si option A) ; fetch depuis le pod qui porte le git ; suppression des routes `/databases` |
| **[Infra]** | charts, quota, profils (services et BDD), réseau, git-gateway inchangé, capacité |
| Ensemble | option git : A ou C |

## Plus tard (hors de ce lot)

- Une BDD par branche : une base logique par branche dans la même instance.
- Plus de deux services (worker, cron).
