# ArgoCD — Application racine d'un cluster

Ce dossier est un **chart Helm** : l'Application racine (app-of-apps) d'un
cluster `<org>-<env>`. La pipeline de `cluster-k8s-deployment`
(`ansible/playbooks/06-argocd-bootstrap.yml`) installe ArgoCD puis crée cette
Application racine avec les paramètres du cluster — **rien n'est écrit par
cluster dans ce repo**.

```
argocd/
  values.yaml                     # paramètres (fournis par la pipeline) + versions figées
  templates/
    projects.yaml                 # AppProjects platform / clients
    applications/                 # une Application par composant
    applicationsets/              # déploiements clients (argocd-client-deployment/<org>-<env>/...)
  legacy-prod/                    # fichiers du cluster de prod actuel (appliqués à la main)
```

## Paramètres (passés par la pipeline)

| Valeur | Source |
|---|---|
| `cluster.org`, `cluster.env` | nom du cluster `<org>-<env>` |
| `cluster.domain` | `<org>-<env>.<base_domain>` (Terraform) |
| `cluster.ingressIP` | IP MetalLB de Traefik (Terraform) |
| `nfs.server`, `nfs.share` | partage NFS dédié au cluster (Terraform) |
| `git.kubernetes.revision` | `kubernetes_git_revision` (Terraform) — branche en test, tag en prod |

## Vagues (sync waves)

| Wave | Applications |
|---|---|
| −6 | AppProjects `platform`, `clients` ; fiche du cluster `kube-public/devver-cluster-info` (+ RBAC de lecture) |
| −5 | `argocd` (ArgoCD se gère lui-même) |
| −4 | `external-secrets` |
| −3 | `platform-secrets` (namespaces, stores Vault, secrets de la stack, repos Argo), `csi-driver-nfs` |
| −2 | `argocd-image-updater` (non bloquant), `storage` : StorageClass `nfs-<org>-<env>` (par défaut, `Retain`) et `nfs-<org>-<env>-clients` (données clients, `Delete`) sur le partage du cluster |
| −1 | `cert-manager` |
| 0 | `cert-manager-issuers`, `traefik-middlewares`, `external-dns` (désactivé) |
| 1 | `kasten` (désactivé), `kube-prometheus-stack` (non bloquant, [supervision](../monitoring/README.md)), `network-policies` (non bloquant, [flux autorisés](../network-policies/README.md)) |
| 2 | `minio`, `logto`, `mongo-db`, `monitoring` (non bloquant) |
| 3 | `backend-service`, `frontend-app`, `landing-page`, `documentation-app`, `uptime-kuma` |
| 4 | ApplicationSets `client-deployment`, `client-services` |

Chaque vague attend que les Applications de la précédente soient *Healthy*
(contrôle de santé des Applications dans `argocd-cm`, posé par l'Application
`argocd`). Un composant bloqué (ex: secret à `CHANGEME` dans Vault) bloque
les vagues suivantes **et toute nouvelle synchro** de l'Application racine
jusqu'à ce qu'il soit corrigé.

### Composants non bloquants

Une Application annotée `devver.app/non-blocking: "true"` garde son état réel
dans ArgoCD, mais le contrôle de santé la voit *Healthy* : son échec ne gèle
pas le cluster. À réserver aux composants qui peuvent légitimement attendre
une action manuelle — aujourd'hui `backend-service` (secrets Logto saisis
après l'installation). Paramètre `nonBlocking` du helper `root.stackApp` /
`root.appMeta` (`templates/_helpers.tpl`).

### Ne jamais modifier une Application de la stack à la main

Les Applications de la stack portent `argocd.argoproj.io/sync-options:
Replace=true` (`root.appMeta`). Quand git les change, la racine les remplace
en entier, ce qui retire tout ce qui a été posé à la main (`argocd app set`,
paramètres dans l'UI). Un apply, client-side comme server-side, gardait ces
champs : un `image.tag` posé à la main bloquait un bump de version fait dans
git (#43). Tant que git ne change pas l'Application, la modification manuelle
reste en place : pour un essai, changer la valeur dans git.

### Images suivies par Argo CD Image Updater

Exception à la règle ci-dessus : une Application annotée
`devver.app/image-updater: "true"` (paramètre `imageUpdater` de
`root.stackApp` / `root.appMeta`) a ses `spec.source.helm.parameters` gérés
par Argo CD Image Updater (`argocd-image-updater`, vague −2). Un CR
`ImageUpdater` à côté de l'Application indique l'image suivie. Stratégie
`digest` sur un tag mobile : quand le digest change, l'updater écrit le
nouveau `image.tag` dans l'Application, qui redéploie (vérification toutes
les 2 min). Pas de commit git.

L'Application racine (cluster-k8s-deployment, playbook 06) ignore ce champ sur
les Applications annotées (`ignoreDifferences`) et le garde quand elle les
remplace (`RespectIgnoreDifferences=true`). Sans ça, `selfHeal` effacerait les
paramètres à chaque cycle.

Aujourd'hui seule `landing-page` est concernée : elle suit
`ghcr.io/devver-inc/landing-app:latest`, avec le `ghcr-secret` du namespace
`argocd` (Vault `kubernetes-cluster/<org>/<env>/ghcr`, via platform-secrets).

### Stockage des bases clients

Les bases des projets clients (`client-services`) utilisent
`nfs-<org>-<env>-clients`, en `reclaimPolicy: Delete` : quand le backend
supprime une base, le PV et son dossier sur le NAS sont supprimés (#42). La
plateforme (minio, logto, mongo-db) reste sur la classe par défaut, en
`Retain`. Le `storageClassName` d'un StatefulSet ne se modifie pas : une base
créée avant ce changement garde l'ancienne classe.

### Stockage des services code

Un service code (`agent: true`) n'a pas de volume persistant : `/app` (builds,
caches) est un `emptyDir` sur le disque applicatif du worker
(`/var/lib/kubelet`, `worker_extra_disk_size` de cluster-k8s-deployment), hors
quota de stockage du projet. Si le pod est recréé, l'agent refait les builds
depuis le pod git.

### Images dont la source a changé

`images.minio` : `minio/minio` n'est plus publié sur Docker Hub, les nouveaux
clusters utilisent `pgsty/minio` (même entrypoint), version figée.

## Volontairement absent pour l'instant

- **Snapshots de volumes** : pas d'Application dédiée, RKE2 >= 1.36 installe
  déjà les CRD et le contrôleur (`rke2-snapshot-controller*`). À réévaluer
  avec Kasten (version des CRD, VolumeSnapshotClass).
- **DNS / exposition publique** : `dnsTarget` vide et `external-dns`
  désactivé — à configurer avec le Traefik frontal et les enregistrements
  Cloudflare (étape ultérieure).
- **Kasten** : désactivé (`components.kasten`), configuration à revoir.

## Tester le rendu

```bash
helm template root argocd/ --set cluster.org=vr27,cluster.env=dev,\
cluster.domain=vr27-dev.devver.app,nfs.server=192.168.10.5,nfs.share=/volume1/NFS_K8S_VR27_DEV
```
