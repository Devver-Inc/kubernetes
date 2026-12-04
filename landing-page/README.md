# landing-page

Déploiement de la landing page Devver sur Kubernetes.

## Fichiers

| Fichier | Description |
|---|---|
| `namespace.yaml` | Namespace `devver-landing-page` |
| `deployment.yaml` | Déploiement de l'image `ghcr.io/devver-inc/landing-app` (`latest`, digest posé par Image Updater) |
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

- L'image est construite par le dépôt [Devver-Inc/landing-app](https://github.com/Devver-Inc/landing-app) (l'ancien dépôt `landing-page` n'est plus suivi) et hébergée sur GitHub Container Registry (`ghcr.io/devver-inc/landing-app`). Chaque push sur `main` de landing-app publie `:latest` ; Argo CD Image Updater (ImageUpdater `landing-page`, stratégie `digest`) détecte le nouveau digest en 2 min environ et l'écrit dans les `helm.parameters` de l'Application `landing-page`, qui redéploie. Digest déployé : `kubectl get app landing-page -n argocd -o jsonpath='{.spec.source.helm.parameters}'`.
- Un `imagePullSecret` doit être présent dans le namespace pour accéder au registre privé.
- Le certificat TLS est géré automatiquement par cert-manager.
