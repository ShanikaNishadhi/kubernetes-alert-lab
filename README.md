# Kubernetes alert lab

We break a small Kubernetes cluster in 11 ways and measure how long the default Prometheus alerts take to fire.

Each test runs on its own GitHub Actions machine:

1. Create a cluster with [kind](https://kind.sigs.k8s.io) (one control plane node and two worker nodes).
2. Install [kube-prometheus](https://github.com/prometheus-operator/kube-prometheus) with its default alert rules.
3. Start a small web application, and check it from outside the cluster every two seconds.
4. Break one thing.
5. Record when the outside check fails and when each alert fires.

A twelfth test breaks nothing. It shows which alerts fire on a healthy kind cluster, so they aren't counted.

| Test | What we break |
|---|---|
| app-crash | The application stops right after it starts |
| wrong-health-check | The readiness check asks for a page that doesn't exist |
| app-errors | Every page returns an error, but the health check still passes |
| memory-leak | The application uses more memory than its limit allows |
| cpu-limit | The application needs more CPU than its limit allows |
| missing-image | The new version points to an image that doesn't exist |
| node-down | The worker node with the application is switched off |
| pod-network | Pods on one node lose their network connection |
| dns-down | The cluster's DNS service is stopped |
| api-server-down | The Kubernetes API server is stopped |
| etcd-full | The cluster's database, etcd, runs out of space |

To run it, open **Actions**, choose **Alert lab** and select **Run workflow**. Every run saves a `result.json` file for each test.
