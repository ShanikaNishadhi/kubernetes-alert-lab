#!/usr/bin/env bash
# Creates the cluster, installs kube-prometheus with its default alert rules, and starts the test application.
set -euo pipefail
cd "$(dirname "$0")"
kind create cluster --config kind.yaml --image "$NODE_IMAGE" --wait 3m
if [ "$SCENARIO" = etcd-full ]; then
  # Done before monitoring is installed, because the restart would set off an alert.
  # A small limit, so etcd can be filled in seconds. The default limit is 2 GB.
  docker exec kind-control-plane sed -i 's/^    - etcd$/    - etcd\n    - --quota-backend-bytes=100000000/' /etc/kubernetes/manifests/etcd.yaml
  # Wait until etcd is running with the new limit and the API server answers again.
  for i in $(seq 60); do docker exec kind-control-plane sh -c 'cat /proc/[0-9]*/cmdline 2>/dev/null | tr "\0" " "' | grep -q -- '--quota-backend-bytes=100000000' && break; sleep 3; [ "$i" = 60 ] && { echo "etcd didn't restart with the new limit"; exit 1; }; done
  for i in $(seq 60); do kubectl get --raw=/readyz >/dev/null 2>&1 && break; sleep 3; done
  sleep 20; kubectl get --raw=/readyz
fi
# Keep monitoring off kind-worker2, the node that gets broken.
kubectl cordon kind-worker2
git clone -q --depth 1 --branch "$KUBE_PROMETHEUS" https://github.com/prometheus-operator/kube-prometheus.git /tmp/kp
# Grafana isn't needed, and the network policies would block access from outside the cluster.
rm -f /tmp/kp/manifests/grafana-* /tmp/kp/manifests/*networkPolicy.yaml
kubectl apply --server-side -f /tmp/kp/manifests/setup >/dev/null
kubectl wait --for condition=Established --all crd --timeout=2m >/dev/null
kubectl apply -f /tmp/kp/manifests >/dev/null
kubectl create namespace shop
kubectl create configmap app -n shop --from-file=app.py
kubectl apply -f app.yaml
for i in $(seq 60); do kubectl get statefulset -n monitoring prometheus-k8s alertmanager-main >/dev/null 2>&1 && break; sleep 3; done
kubectl rollout status -n monitoring statefulset/prometheus-k8s --timeout=6m
kubectl rollout status -n monitoring statefulset/alertmanager-main --timeout=6m
kubectl wait -n monitoring --for=condition=Available deployment --all --timeout=5m
kubectl uncordon kind-worker2
kubectl rollout status -n shop deployment/shop --timeout=3m
if [ "${BETTER:-false}" = true ]; then kubectl apply -f better-alerts.yaml; fi
kubectl get pods -A -o wide
