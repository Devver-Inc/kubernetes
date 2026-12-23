#!/usr/bin/env python3
"""Génère monitoring/dashboards/*.json (tableaux de bord Grafana Devver).

Usage : python3 monitoring/gen-dashboards.py monitoring/dashboards
"""
import json
import sys

OUT = sys.argv[1]
DS = {"type": "prometheus", "uid": "prometheus"}
NODE = ' * on (instance) group_left (nodename) node_uname_info'


class Board:
    def __init__(self):
        self.panels = []
        self.y = 0
        self.x = 0
        self.rowh = 0
        self.id = 1

    def row(self, title):
        self.newline()
        self.panels.append({"type": "row", "title": title, "collapsed": False,
                            "gridPos": {"h": 1, "w": 24, "x": 0, "y": self.y}, "id": self.next(), "panels": []})
        self.y += 1

    def newline(self):
        if self.x:
            self.y += self.rowh
            self.x = 0
            self.rowh = 0

    def next(self):
        self.id += 1
        return self.id

    def add(self, panel, w, h):
        if self.x + w > 24:
            self.newline()
        panel["gridPos"] = {"h": h, "w": w, "x": self.x, "y": self.y}
        panel["id"] = self.next()
        panel.setdefault("datasource", DS)
        self.panels.append(panel)
        self.x += w
        self.rowh = max(self.rowh, h)


def target(expr, legend="", ref="A", instant=False, fmt=None):
    t = {"datasource": DS, "expr": expr, "legendFormat": legend, "refId": ref}
    if instant:
        t.update({"instant": True, "range": False})
    if fmt:
        t["format"] = fmt
    return t


def stat(title, expr, unit="short", thresholds=None, desc=""):
    steps = thresholds or [{"color": "green", "value": None}]
    return {"type": "stat", "title": title, "description": desc,
            "targets": [target(expr, instant=True)],
            "fieldConfig": {"defaults": {"unit": unit, "thresholds": {"mode": "absolute", "steps": steps},
                                         "color": {"mode": "thresholds"}}, "overrides": []},
            "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                        "colorMode": "value", "graphMode": "none", "textMode": "auto", "justifyMode": "auto"}}


def ts(title, targets, unit="short", desc="", stack=False, maxv=None, legend_calcs=("mean", "max")):
    d = {"unit": unit, "custom": {"lineWidth": 1, "fillOpacity": 15 if stack else 5,
                                  "stacking": {"mode": "normal" if stack else "none", "group": "A"},
                                  "showPoints": "never"}}
    if maxv is not None:
        d["max"] = maxv
        d["min"] = 0
    return {"type": "timeseries", "title": title, "description": desc, "targets": targets,
            "fieldConfig": {"defaults": d, "overrides": []},
            "options": {"legend": {"displayMode": "table", "placement": "right", "calcs": list(legend_calcs),
                                   "sortBy": "Max", "sortDesc": True},
                        "tooltip": {"mode": "multi", "sort": "desc"}}}


def table(title, targets, organize, overrides, desc="", sort=None):
    return {"type": "table", "title": title, "description": desc, "targets": targets,
            "transformations": [{"id": "merge", "options": {}},
                                {"id": "organize", "options": organize}],
            "fieldConfig": {"defaults": {"custom": {"align": "auto", "cellOptions": {"type": "auto"}}},
                            "overrides": overrides},
            "options": {"showHeader": True, "cellHeight": "sm",
                        "sortBy": [{"displayName": sort, "desc": True}] if sort else []}}


def unit_override(name, unit, decimals=None):
    props = [{"id": "unit", "value": unit}]
    if decimals is not None:
        props.append({"id": "decimals", "value": decimals})
    return {"matcher": {"id": "byName", "options": name}, "properties": props}


def dashboard(uid, title, board, templating=None, desc=""):
    return {"uid": uid, "title": title, "description": desc, "tags": ["devver"], "timezone": "browser",
            "editable": True, "graphTooltip": 1, "schemaVersion": 39, "version": 1,
            "time": {"from": "now-6h", "to": "now"}, "refresh": "1m",
            "templating": {"list": templating or []}, "annotations": {"list": []},
            "panels": board.panels, "links": [
                {"title": "Tableaux Devver", "type": "dashboards", "tags": ["devver"], "asDropdown": True}]}


RED = [{"color": "green", "value": None}, {"color": "red", "value": 1}]

# ---------------------------------------------------------------- Vue globale
b = Board()
b.row("Cluster")
b.add(stat("Nœuds Ready", 'sum(kube_node_status_condition{condition="Ready",status="true"})'), 4, 4)
b.add(stat("Nœuds NotReady", 'sum(kube_node_status_condition{condition="Ready",status!="true"})', thresholds=RED), 4, 4)
b.add(stat("Pods Running", 'sum(kube_pod_status_phase{phase="Running"})'), 4, 4)
b.add(stat("Pods en échec / attente", 'sum(kube_pod_status_phase{phase=~"Pending|Failed|Unknown"})', thresholds=RED), 4, 4)
b.add(stat("Projets clients", 'count(kube_namespace_labels{label_project!=""})'), 4, 4)
b.add(stat("Alertes actives", 'count(ALERTS{alertstate="firing",alertname!~"Watchdog|InfoInhibitor"}) or vector(0)',
           thresholds=RED, desc="Détail : Alerting > Alert rules, datasource Alertmanager."), 4, 4)

b.row("Nœuds")
b.add(ts("CPU par nœud", [target('1 - avg by (nodename) (rate(node_cpu_seconds_total{mode="idle"}[5m])' + NODE + ')', "{{nodename}}")],
         unit="percentunit", maxv=1), 8, 8)
b.add(ts("Mémoire utilisée par nœud", [target('(1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)' + NODE, "{{nodename}}")],
         unit="percentunit", maxv=1), 8, 8)
b.add(ts("Disque système par nœud (/)", [target('(1 - node_filesystem_avail_bytes{mountpoint="/",fstype!="tmpfs"} / node_filesystem_size_bytes{mountpoint="/",fstype!="tmpfs"})' + NODE, "{{nodename}}")],
         unit="percentunit", maxv=1), 8, 8)
b.add(ts("Requests CPU / allouable", [target('sum by (node) (kube_pod_container_resource_requests{resource="cpu"}) / sum by (node) (kube_node_status_allocatable{resource="cpu"})', "{{node}}")],
         unit="percentunit", maxv=1.2, desc="Réservé par les pods (requests), ce qui décide du placement des nouveaux pods."), 8, 8)
b.add(ts("Requests mémoire / allouable", [target('sum by (node) (kube_pod_container_resource_requests{resource="memory"}) / sum by (node) (kube_node_status_allocatable{resource="memory"})', "{{node}}")],
         unit="percentunit", maxv=1.2), 8, 8)
b.add(ts("Réseau des nœuds", [
    target('sum by (nodename) (rate(node_network_receive_bytes_total{device!~"lo|veth.*|cali.*|flannel.*|cni.*|vxlan.*"}[5m])' + NODE + ')', "{{nodename}} reçu"),
    target('-sum by (nodename) (rate(node_network_transmit_bytes_total{device!~"lo|veth.*|cali.*|flannel.*|cni.*|vxlan.*"}[5m])' + NODE + ')', "{{nodename}} émis", "B")],
    unit="Bps"), 8, 8)

b.row("Stockage NFS")
b.add(stat("Partage NFS utilisé", 'max(kubelet_volume_stats_used_bytes / kubelet_volume_stats_capacity_bytes)', unit="percentunit",
           thresholds=[{"color": "green", "value": None}, {"color": "orange", "value": 0.75}, {"color": "red", "value": 0.85}],
           desc="Les PVC du cluster sont des sous-dossiers d'un même partage : l'usage remonté est celui du partage entier."), 8, 5)
b.add(stat("Partage NFS libre", 'min(kubelet_volume_stats_available_bytes)', unit="bytes"), 8, 5)
b.add(stat("PVC liés", 'count(kube_persistentvolumeclaim_status_phase{phase="Bound"} == 1)'), 8, 5)

b.row("Namespaces (top 10)")
b.add(ts("CPU par namespace", [target('topk(10, devver:namespace_cpu_usage_cores:rate5m)', "{{namespace}}")], unit="cores", stack=True), 12, 9)
b.add(ts("Mémoire par namespace", [target('topk(10, devver:namespace_memory_working_set_bytes)', "{{namespace}}")], unit="bytes", stack=True), 12, 9)

b.row("Trafic HTTP (Traefik)")
b.add(ts("Requêtes / s par code", [target('sum by (code) (rate(traefik_service_requests_total[5m]))', "{{code}}")], unit="reqps", stack=True), 12, 8)
b.add(ts("Top 10 services (req/s)", [target('topk(10, sum by (service) (rate(traefik_service_requests_total[5m])))', "{{service}}")], unit="reqps"), 12, 8)
b.add(ts("Latence p95 par service", [target('histogram_quantile(0.95, sum by (le, service) (rate(traefik_service_request_duration_seconds_bucket[5m])))', "{{service}}")], unit="s"), 12, 8)
b.add(ts("Taux de 5xx par service", [target('sum by (service) (rate(traefik_service_requests_total{code=~"5.."}[5m])) / sum by (service) (rate(traefik_service_requests_total[5m])) > 0', "{{service}}")],
         unit="percentunit"), 12, 8)

b.row("Plateforme")
b.add(table("Applications Argo CD", [target('max by (name, sync_status, health_status) (argocd_app_info)', ref="A", instant=True, fmt="table")],
            {"excludeByName": {"Time": True, "Value": True}, "renameByName": {"name": "Application", "sync_status": "Sync", "health_status": "Santé"}},
            [{"matcher": {"id": "byName", "options": "Santé"}, "properties": [
                {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                {"id": "mappings", "value": [{"type": "value", "options": {
                    "Healthy": {"color": "green", "index": 0}, "Progressing": {"color": "blue", "index": 1},
                    "Degraded": {"color": "red", "index": 2}, "Missing": {"color": "orange", "index": 3}}}]}]}]), 12, 10)
b.add(table("Certificats (jours avant expiration)", [target('(max by (namespace, name) (certmanager_certificate_expiration_timestamp_seconds) - time()) / 86400', ref="A", instant=True, fmt="table")],
            {"excludeByName": {"Time": True}, "renameByName": {"namespace": "Namespace", "name": "Certificat", "Value": "Jours"}},
            [unit_override("Jours", "none", 0),
             {"matcher": {"id": "byName", "options": "Jours"}, "properties": [
                 {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                 {"id": "thresholds", "value": {"mode": "absolute", "steps": [
                     {"color": "red", "value": None}, {"color": "orange", "value": 14}, {"color": "green", "value": 30}]}}]}],
            sort=None), 12, 10)
b.add(ts("ExternalSecrets non synchronisés", [target('sum by (namespace, name) (externalsecret_status_condition{condition="Ready",status="False"}) > 0', "{{namespace}}/{{name}}")],
         desc="Vide = tout va bien. Un secret ici = Vault scellé, injoignable ou chemin absent."), 12, 7)
b.add(ts("Redémarrages de conteneurs (1 h)", [target('topk(10, devver:namespace_container_restarts:increase1h > 0)', "{{namespace}}")]), 12, 7)

with open(f"{OUT}/devver-overview.json", "w") as f:
    json.dump(dashboard("devver-overview", "Devver / Vue globale", b,
                        desc="Santé du cluster, des nœuds, du stockage, du trafic et de la plateforme."), f, indent=2, ensure_ascii=False)

# ---------------------------------------------------------------- Clients
F = '{organization=~"$organization", project=~"$project"}'
tpl = [
    {"name": "organization", "label": "Organisation", "type": "query", "datasource": DS,
     "query": {"query": 'label_values(kube_namespace_labels{label_project!=""}, label_organization)', "refId": "org"},
     "definition": 'label_values(kube_namespace_labels{label_project!=""}, label_organization)',
     "includeAll": True, "multi": True, "allValue": ".*", "current": {"text": "All", "value": "$__all"}, "refresh": 2, "sort": 1},
    {"name": "project", "label": "Projet", "type": "query", "datasource": DS,
     "query": {"query": 'label_values(kube_namespace_labels{label_organization=~"$organization", label_project!=""}, label_project)', "refId": "proj"},
     "definition": 'label_values(kube_namespace_labels{label_organization=~"$organization", label_project!=""}, label_project)',
     "includeAll": True, "multi": True, "allValue": ".*", "current": {"text": "All", "value": "$__all"}, "refresh": 2, "sort": 1},
]
NS = 'namespace=~"p-($project)"'

c = Board()
c.row("Synthèse")
c.add(stat("Projets", f'count(devver:client_pods_running{F}) or vector(0)'), 4, 4)
c.add(stat("Pods Running", f'sum(devver:client_pods_running{F}) or vector(0)'), 4, 4)
c.add(stat("CPU utilisé", f'sum(devver:client_cpu_usage_cores:rate5m{F}) or vector(0)', unit="cores"), 4, 4)
c.add(stat("Mémoire utilisée", f'sum(devver:client_memory_working_set_bytes{F}) or vector(0)', unit="bytes"), 4, 4)
c.add(stat("Requêtes HTTP", f'sum(devver:client_http_requests:rate5m{F}) or vector(0)', unit="reqps"), 4, 4)
c.add(stat("Redémarrages (1 h)", f'sum(devver:client_container_restarts:increase1h{F}) or vector(0)',
           thresholds=[{"color": "green", "value": None}, {"color": "orange", "value": 1}, {"color": "red", "value": 5}]), 4, 4)

cols = [
    ("A", "devver:client_pods_running", "Pods", "none"),
    ("B", "devver:client_cpu_usage_cores:rate5m", "CPU utilisé", "cores"),
    ("C", "devver:client_cpu_requests_cores", "CPU réservé", "cores"),
    ("D", "devver:client_memory_working_set_bytes", "Mémoire utilisée", "bytes"),
    ("E", "devver:client_memory_requests_bytes", "Mémoire réservée", "bytes"),
    ("F", "devver:client_memory_limits_bytes", "Mémoire limite", "bytes"),
    ("G", "devver:client_network_receive_bytes:rate5m", "Réseau reçu", "Bps"),
    ("H", "devver:client_network_transmit_bytes:rate5m", "Réseau émis", "Bps"),
    ("I", "devver:client_http_requests:rate5m", "Req HTTP/s", "reqps"),
    ("J", "devver:client_container_restarts:increase1h", "Redém. 1 h", "none"),
]
rename = {"organization": "Organisation", "project": "Projet", "namespace": "Namespace"}
exclude = {"Time": True, "label_organization": True, "label_project": True}
for ref, _, name, _ in cols:
    rename[f"Value #{ref}"] = name
c.add(table("Usage par projet (instantané)",
            [target(f'max by (organization, project, namespace) ({m}{F})', ref=r, instant=True, fmt="table") for r, m, _, _ in cols],
            {"excludeByName": exclude, "renameByName": rename,
             "indexByName": {"Organisation": 0, "Projet": 1, "Namespace": 2}},
            [unit_override(n, u, 2 if u == "cores" else None) for _, _, n, u in cols],
            desc="Une ligne par projet client (namespace p-<projet>). Réservé = requests, base du placement ; limite = plafond mémoire avant OOMKill.",
            sort="Mémoire utilisée"), 24, 9)

c.row("Ressources dans le temps")
c.add(ts("CPU par projet", [target(f'devver:client_cpu_usage_cores:rate5m{F}', "{{organization}} / {{project}}")], unit="cores", stack=True), 12, 8)
c.add(ts("Mémoire par projet", [target(f'devver:client_memory_working_set_bytes{F}', "{{organization}} / {{project}}")], unit="bytes", stack=True), 12, 8)
c.add(ts("CPU utilisé / réservé", [target(f'devver:client_cpu_usage_cores:rate5m{F} / devver:client_cpu_requests_cores{F}', "{{project}}")],
         unit="percentunit", desc="> 100 % : le projet consomme plus que ce qu'il réserve (il profite du CPU libre du nœud)."), 12, 8)
c.add(ts("Mémoire utilisée / limite", [target(f'devver:client_memory_working_set_bytes{F} / devver:client_memory_limits_bytes{F}', "{{project}}")],
         unit="percentunit", maxv=1, desc="Proche de 100 % : risque d'OOMKill."), 12, 8)

c.row("Trafic")
c.add(ts("Requêtes HTTP / s par projet", [target(f'devver:client_http_requests:rate5m{F}', "{{project}}")], unit="reqps", stack=True,
         desc="Requêtes reçues par Traefik vers les routes du namespace du projet (previews, déploiements)."), 12, 8)
c.add(ts("Réseau par projet", [
    target(f'devver:client_network_receive_bytes:rate5m{F}', "{{project}} reçu"),
    target(f'-devver:client_network_transmit_bytes:rate5m{F}', "{{project}} émis", "B")], unit="Bps"), 12, 8)
c.add(ts("Codes HTTP (projets choisis)", [target('sum by (code) (rate(traefik_service_requests_total{service=~"p-($project)-.*"}[5m]))', "{{code}}")],
         unit="reqps", stack=True), 12, 8)
c.add(ts("Latence p95 (projets choisis)", [target('histogram_quantile(0.95, sum by (le, namespace) (label_replace(rate(traefik_service_request_duration_seconds_bucket{service=~"p-($project)-.*"}[5m]), "namespace", "$1", "service", "(p-[0-9a-f]{24})-.*")))', "{{namespace}}")],
         unit="s"), 12, 8)

c.row("Pods (projets choisis)")
c.add(ts("CPU par pod", [target(f'sum by (namespace, pod) (rate(container_cpu_usage_seconds_total{{{NS}, container!="", image!=""}}[5m]))', "{{pod}}")], unit="cores"), 12, 8)
c.add(ts("Mémoire par pod", [target(f'sum by (namespace, pod) (container_memory_working_set_bytes{{{NS}, container!="", image!=""}})', "{{pod}}")], unit="bytes"), 12, 8)
c.add(table("Pods",
            [target(f'max by (namespace, pod, phase) (kube_pod_status_phase{{{NS}}} == 1)', ref="A", instant=True, fmt="table"),
             target(f'sum by (namespace, pod) (kube_pod_container_status_restarts_total{{{NS}}})', ref="B", instant=True, fmt="table")],
            {"excludeByName": {"Time": True, "Value #A": True},
             "renameByName": {"namespace": "Namespace", "pod": "Pod", "phase": "Phase", "Value #B": "Redémarrages"}},
            []), 24, 8)

with open(f"{OUT}/devver-clients.json", "w") as f:
    json.dump(dashboard("devver-clients", "Devver / Clients", c, tpl,
                        desc="Usage des projets clients (namespaces p-<projet>) : CPU, mémoire, réseau, HTTP, pods."), f, indent=2, ensure_ascii=False)
print("ok")
