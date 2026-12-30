# network-policies

Ferme l'entrée des namespaces de la plateforme, puis ouvre seulement les flux listés dans [values.yaml](values.yaml). Déployé par Argo CD (`argocd/templates/applications/54-network-policies.yaml`).

## Flux autorisés

| Cible | Port | Depuis |
|---|---|---|
| Backend | 3000 | Traefik, git-gateway, services code des projets clients |
| Frontend, landing page | 80 | Traefik |
| Documentation | 5173 | Traefik |
| git-gateway | 2222 | Traefik |
| Logto | 3001, 3002 | Traefik |
| Postgres de Logto | 5432 | Logto |
| MinIO | 9000 ; 9001 (console) | Traefik ; backend sur 9000 |
| MongoDB | 27017 | backend, Uptime Kuma |
| OpenTunnel | 8443, 8080 | Traefik |
| MySQL d'OpenTunnel | 3306 | OpenTunnel |
| Uptime Kuma | 3001 | Traefik |
| Grafana | 3000 | Traefik, Prometheus |
| Prometheus | 9090 | Prometheus, Grafana, backend |
| Alertmanager | 9093 | Prometheus, Grafana |
| Métriques de cert-manager, External Secrets, kube-state-metrics | 9402, 8080 | Prometheus |
| Webhooks d'admission (cert-manager, External Secrets, Prometheus Operator) | 10250 | toutes les sources : l'API server appelle depuis l'adresse d'un nœud |

Argo CD garde en plus les policies de son propre chart, dont `argocd-server`, ouvert à tout le cluster.

## Hors périmètre

- **Sortie** : non filtrée pour la plateforme. Celle des projets clients l'est.
- **`kube-system` et `metallb-system`** : gérés par RKE2, en grande partie sur le réseau des nœuds.
- **Kasten et external-dns** : désactivés. À ajouter ici à leur activation (Kasten devra joindre MongoDB et Postgres).

## Ajouter un flux

1. Si la source est nouvelle, l'ajouter dans `peers`.
2. Ajouter la règle sous le namespace **cible**, avec le port du conteneur (pas celui du Service).
3. Vérifier avec `./network-policies/test.sh`.

`kubectl port-forward` continue de fonctionner. Un accès par le proxy de l'API server (`/api/v1/.../proxy/`) peut être bloqué.

## Tester

```sh
./network-policies/test.sh   # KUBECONFIG du cluster à tester
```

Le script lance un pod temporaire dans `default` et vérifie qu'il ne joint aucun service fermé, puis que Prometheus lit toujours toutes ses cibles et que les URLs publiques répondent.
