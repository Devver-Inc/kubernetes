#!/usr/bin/env bash
# Vérifie les NetworkPolicies de la plateforme : flux fermés depuis un pod
# quelconque, puis flux utiles toujours ouverts. Code retour 1 si un test échoue.
set -uo pipefail

fail=0
ok() { echo "ok     $1"; }
ko() { echo "ÉCHEC  $1"; fail=1; }
pod="netpol-test-$$"
trap 'kubectl delete pod -n default "$pod" --ignore-not-found --wait=false >/dev/null' EXIT

kubectl run "$pod" -n default --image=busybox:1.37 --restart=Never \
  --command -- sleep 300 >/dev/null &&
  kubectl wait -n default --for=condition=Ready "pod/$pod" --timeout=60s >/dev/null || exit 1

echo "== Fermé depuis un pod de default"
# Témoin : argocd-server est ouvert à tout le cluster. S'il ne répond pas, les
# refus ci-dessous ne prouvent rien.
if kubectl exec -n default "$pod" -- nc -zw3 argocd-server.argocd.svc 80 2>/dev/null; then
  ok "témoin argocd-server joignable"
else
  ko "témoin argocd-server injoignable : tests de blocage non concluants"
fi
for target in \
  backend-service.devver-backend-service:3000 \
  frontend-app-svc.devver-frontend-app:80 \
  landing-page-svc.devver-landing-page:80 \
  documentation-app-svc.devver-documentation-app:80 \
  git-gateway.devver-git-gateway:22 \
  logto-svc.devver-logto:3001 \
  logto-postgres-svc.devver-logto:5432 \
  minio-api-svc.devver-minio:9000 \
  mongodb.devver-mongodb:27017 \
  opentunnel.devver-opentunnel:8080 \
  opentunnel-mysql.devver-opentunnel:3306 \
  uptime-kuma-svc.devver-uptime-kuma:80 \
  kps-grafana.devver-monitoring:80 \
  kps-prometheus.devver-monitoring:9090 \
  kps-alertmanager.devver-monitoring:9093 \
  cert-manager.cert-manager:9402; do
  if kubectl exec -n default "$pod" -- nc -zw3 "${target%:*}.svc" "${target##*:}" 2>/dev/null; then
    ko "$target joignable"
  else
    ok "$target fermé"
  fi
done

echo "== Prometheus lit toutes ses cibles"
down=$(kubectl exec -n devver-monitoring prometheus-kps-0 -c prometheus -- \
  promtool query instant http://localhost:9090 'up == 0') || down="requête impossible"
[ -z "$down" ] && ok "aucune cible perdue" || ko "$down"

echo "== URLs publiques (Traefik)"
for host in $(kubectl get ingress -A -o jsonpath='{range .items[*]}{.spec.rules[*].host}{"\n"}{end}' | tr ' ' '\n' | sort -u); do
  code=$(curl -s -o /dev/null -m 10 -w '%{http_code}' "https://$host/")
  case "$code" in
    000 | 502 | 503 | 504) ko "$host ($code)" ;;
    *) ok "$host ($code)" ;;
  esac
done

exit "$fail"
