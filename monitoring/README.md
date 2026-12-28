# Supervision (Prometheus, Alertmanager, Grafana)

Deux Applications Argo CD, créées par l'Application racine (`argocd/`) :

| Application | Vague | Contenu |
|---|---|---|
| `kube-prometheus-stack` | 1 | chart externe : Prometheus Operator, Prometheus, Alertmanager, Grafana, node-exporter (tous les nœuds), kube-state-metrics, règles et tableaux de bord Kubernetes par défaut. Valeurs dans [argocd/templates/applications/55-kube-prometheus-stack.yaml](../argocd/templates/applications/55-kube-prometheus-stack.yaml) |
| `monitoring` | 2 | ce chart : PodMonitors de la stack, règles et alertes Devver, tableaux de bord Devver |

Les deux sont **non bloquantes** (`devver.app/non-blocking`) : une panne de la
supervision ne gèle pas le déploiement du cluster. Namespace : `devver-monitoring`.

## Accès

- Grafana : `https://grafana.<domaine du cluster>` (ex. `grafana.dev.devver.app`),
  utilisateur `admin`. Mot de passe dans Vault :
  `kubernetes-cluster/<org>/<env>/grafana`, clé `admin_password` (généré par
  la pipeline, `ansible/vars/vault-k8s-secrets.yml` de cluster-k8s-deployment),
  copié dans le Secret `devver-monitoring/grafana-admin` par `platform-secrets`.

  ```sh
  vault kv get -mount=kubernetes-cluster -field=admin_password <org>/<env>/grafana
  ```

  Changer le mot de passe : le modifier dans Vault, attendre la synchro (15 min
  max, ou annotation `force-sync` sur l'ExternalSecret), puis redémarrer
  Grafana (`kubectl -n devver-monitoring rollout restart deploy/kps-grafana`) :
  sans volume, Grafana relit le compte admin au démarrage.

- Prometheus et Alertmanager n'ont pas d'authentification : ils ne sont **pas
  exposés**. Par port-forward :

  ```sh
  kubectl -n devver-monitoring port-forward svc/kps-prometheus 9090
  kubectl -n devver-monitoring port-forward svc/kps-alertmanager 9093
  ```

## Ce qui est collecté

| Source | Comment | Métriques |
|---|---|---|
| Nœuds | node-exporter (DaemonSet, control plane compris) | CPU, mémoire, disques, réseau |
| Conteneurs | kubelet / cAdvisor | CPU, mémoire, réseau par pod et namespace |
| Objets Kubernetes | kube-state-metrics | pods, requests/limits, PVC, labels `organization` / `project` des namespaces clients |
| API server, kubelet, CoreDNS | ServiceMonitors du chart | |
| Traefik | PodMonitor `traefik` | requêtes, codes, latence par service (donc par projet client) |
| Argo CD | PodMonitor `argocd` | état des Applications (`argocd_app_info`) |
| cert-manager | PodMonitor `cert-manager` | expiration des certificats |
| Services code des clients | PodMonitor `client-agents` | mémoire, CPU et état de chaque déploiement (tableau de bord du backend) |
| External Secrets | PodMonitor `external-secrets` | synchro des secrets Vault |

**Pas encore collecté** : etcd, kube-scheduler, kube-controller-manager et
kube-proxy. RKE2 n'expose leurs métriques que sur `127.0.0.1` du nœud ; il
faut d'abord changer la config RKE2 dans `cluster-k8s-deployment`
(`03-cluster-init.yml` : `etcd-expose-metrics`, `bind-address` du scheduler et
du controller-manager, `metrics-bind-address` de kube-proxy), puis passer
`kubeEtcd` / `kubeScheduler` / `kubeControllerManager` / `kubeProxy` à `true`.

## Tableaux de bord Devver (dossier « Devver »)

- **Devver / Vue globale** : nœuds (CPU, mémoire, disque, requests / allouable),
  partage NFS, top namespaces, trafic Traefik, Applications Argo CD,
  certificats, ExternalSecrets, redémarrages.
- **Devver / Clients** : filtres organisation / projet ; tableau d'usage par
  projet (pods, CPU et mémoire utilisés / réservés / limite, réseau, req HTTP,
  redémarrages), courbes par projet, trafic HTTP, détail par pod.

Les tableaux de bord par défaut du chart (Kubernetes / Compute Resources /
Cluster, Namespace, Pod, Node Exporter...) restent disponibles.

Les JSON (`dashboards/*.json`) sont générés par
[gen-dashboards.py](gen-dashboards.py) : modifier le script, puis
`python3 monitoring/gen-dashboards.py monitoring/dashboards` et commiter les
deux. Une modification faite dans l'UI de Grafana est perdue au redémarrage
du pod (pas de volume).

## Règles d'enregistrement (`templates/rules.yaml`)

`devver:namespace_*` (par namespace) puis `devver:client_*` (namespaces
`p-*`, avec les labels `organization` et `project`) : CPU, mémoire,
requests/limits, réseau, pods, redémarrages, requêtes HTTP et 5xx. Elles
servent aux tableaux de bord et peuvent servir de base à une facturation à
l'usage, par exemple :

```promql
sum by (organization) (devver:client_memory_working_set_bytes)
```

Limite connue : l'espace disque **par projet** n'est pas mesurable sur le NFS
(kubelet remonte l'usage du partage entier pour chaque PVC).

## Alertes

Règles par défaut de kube-prometheus-stack (nœuds, pods en CrashLoop, PVC,
Prometheus...), plus les alertes Devver : Application Argo CD dégradée ou
OutOfSync, certificat non prêt ou bientôt expiré, ExternalSecret non
synchronisé, partage NFS presque plein, 5xx Traefik, conteneur proche de sa
limite mémoire, pod client qui ne démarre pas. Seuils : `values.yaml`
(`alerts`).

**Aucune notification n'est envoyée** pour l'instant (receiver `null`) : les
alertes se lisent dans Grafana (*Alerting > Alert rules*). Pour notifier
(mail, Discord, Slack...), ajouter un receiver dans
`alertmanager.config` de `55-kube-prometheus-stack.yaml`, avec son secret
(webhook, mot de passe SMTP) dans Vault, lu par un ExternalSecret.

## Stockage et ressources

- Prometheus : PVC 10 Gi sur la StorageClass du cluster (NFS), rétention 10 jours
  ou 8 Go. Prometheus déconseille le NFS ; acceptable pour le dev, à revoir pour
  une prod (disque local).
- Alertmanager : PVC 1 Gi (silences). Grafana : sans volume.
- Requests totales ≈ 0,3 vCPU et 1 Gi de mémoire (Prometheus : 512 Mi, limite 1,5 Gi).
