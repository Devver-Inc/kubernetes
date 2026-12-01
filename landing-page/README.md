# landing-page

Déploiement de la landing page Devver sur Kubernetes.

## Fichiers

| Fichier | Description |
|---|---|
| `namespace.yaml` | Namespace `devver-landing-page` |
| `deployment.yaml` | Déploiement de l'image `ghcr.io/devver-inc/landing-app` (tag figé dans `values.yaml`) |
| `svc.yaml` | Service ClusterIP exposant le port 80 |
| `ingress.yaml` | Ingress Traefik avec TLS Let's Encrypt |

## Installation

```bash
kubectl apply -f namespace.yaml
kubectl apply -f deployment.yaml
kubectl apply -f svc.yaml
kubectl apply -f ingress.yaml
```

## Notes

- L'image est construite par le dépôt [Devver-Inc/landing-app](https://github.com/Devver-Inc/landing-app) (l'ancien dépôt `landing-page` n'est plus suivi) et hébergée sur GitHub Container Registry (`ghcr.io/devver-inc/landing-app`). Une nouvelle version = un tag git sur landing-app, puis bump de `image.tag` par PR.
- Un `imagePullSecret` doit être présent dans le namespace pour accéder au registre privé.
- Le certificat TLS est géré automatiquement par cert-manager.
