# shopstack-web Helm chart

Deploys the ShopStack web tier (server-rendered HTML) on Kubernetes. Published by CI to `oci://ghcr.io/gopal-devops-labs/charts/shopstack-web` and signed with cosign (keyless). A published version is never overwritten.

## What it creates

| Object | Notes |
| --- | --- |
| Deployment `shopstack-web` (or a Rollout in canary mode, below) | Pod Security `restricted`: uid 10001, read-only root filesystem, all capabilities dropped, RuntimeDefault seccomp, no ServiceAccount token. Startup, liveness (`/healthz`) and readiness (`/readyz`) probes; `preStop` sleep so the Service stops sending traffic before SIGTERM. Rolling update adds a pod before removing one. Replicas spread across nodes, per revision. |
| Service, ServiceAccount | Port 8080. The ServiceAccount has no permissions. No secrets: the web tier has none. Settings are environment variables in the pod template, not a shared ConfigMap: each revision keeps its own, so a canary abort or a rollback can't leave pods with the new settings. |
| HorizontalPodAutoscaler, PodDisruptionBudget | CPU 70%, 2 to 3 replicas; `minAvailable: 1`. |
| NetworkPolicy | In: from `networkPolicy.ingressFrom` (any source when empty) on 8080. Out: to the API pods on 8000 only (DNS comes from the namespace's policy). |
| ServiceMonitor (optional) | Off by default. For a Prometheus Operator: scrape `/metrics` on port 8080 of every pod, through the Service. In canary mode each series also carries the pod's revision (`rollouts_pod_template_hash`), so the canary can be measured on its own. |
| `helm test` pod | Checks `/readyz` through the Service. |

`/readyz` doesn't check the API on purpose: if the API is down, the web pods stay in the Service and show a friendly 503 page instead of disappearing.

## What the platform provides

1. **A namespace** labeled for Pod Security `restricted` (enforce).
2. **The API** in the same namespace, as the `shopstack-api` release (or set `config.apiBaseUrl` and `networkPolicy.api`). Deploy the API first.
3. **A way in:** a Gateway or ingress controller (list its namespace in `networkPolicy.ingressFrom`), or `kubectl port-forward` in the lab.
4. **metrics-server** for the HPA.
5. **The Argo Rollouts controller**, only if canary mode is on, and the AnalysisTemplate named in any `analysis` step.
6. **Only with `metrics.serviceMonitor.enabled`:** the Prometheus Operator, and a network policy that lets Prometheus reach port 8080 if `networkPolicy.ingressFrom` restricts callers.

## Canary mode (Argo Rollouts)

With `rollout.enabled: true` the chart renders an Argo Rollouts `Rollout` instead of the Deployment. The pods are identical (one shared template); the HPA targets the Rollout; spreading across nodes uses the Rollout's revision label. A new version then moves through `rollout.steps`. The defaults:

| Step | What happens |
| --- | --- |
| `setWeight: 25` | About a quarter of the pods run the new version (1 of 4) |
| `pause: {}` | Waits for a person: `kubectl argo rollouts promote shopstack-web` continues, `abort` returns every pod to the stable version |
| `setWeight: 50` | Half the pods |
| `pause: {duration: 60s}` | Then the rest |

A **rollback skips the steps.** Going back to an older version, one of the last `rollout.rollbackWindow` (default 2) that ran before the current one, returns every pod to it at once, without pausing: during an incident the way back should be quick. That covers reverting the version in Git and `kubectl argo rollouts undo`. Argo Rollouts decides by age: the target's ReplicaSet must be older than the running stable one. So releasing the newer version again after a rollback (reverting the revert) is a new release and goes through the steps, as it should. Set it to `0` to send rollbacks through the steps too.

Without a traffic router (gateway or service mesh) the weight is a share of pods, so traffic follows roughly and the smallest step is one pod.

An **`analysis` step** can replace the manual pause: it runs an AnalysisTemplate the platform provides (Prometheus queries on the canary's error rate and latency). A pass continues the rollout, a failure aborts it, and an inconclusive result pauses it for a person. The chart passes every analysis step three arguments, so the template can pick out this release's canary pods:

| Argument | Value |
| --- | --- |
| `service` | The Service name (the `service` label on the scraped series) |
| `namespace` | The release namespace |
| `canary-hash` | The new revision's `rollouts-pod-template-hash` |

```yaml
rollout:
  steps:
    - setWeight: 25
    - analysis:
        templates:
          - templateName: canary-health
    - setWeight: 50
    - pause: {duration: 60s}
```

Extra `args` are passed through; the three above can't be overridden. The analysis needs `metrics.serviceMonitor.enabled`. Off by default, so installs without Argo Rollouts are unchanged. CI renders and validates both modes (`ci/ci-values.yaml`, `ci/rollout-values.yaml`).

## Install

```bash
helm upgrade --install shopstack-web oci://ghcr.io/gopal-devops-labs/charts/shopstack-web --version 0.4.2 \
  --namespace shopstack --values my-environment.yaml \
  --wait --rollback-on-failure --timeout 5m
helm test shopstack-web --namespace shopstack
```

Letting only the gateway's namespace in:

```yaml
networkPolicy:
  ingressFrom:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: gateway
```

**Verify before installing.** The signature's identity is shopstack-ci's `helm-chart.yml`:

```bash
CHART=ghcr.io/gopal-devops-labs/charts/shopstack-web
DIGEST=$(helm show chart oci://$CHART --version 0.4.2 2>&1 >/dev/null | sed -n 's/^Digest: //p')
cosign verify $CHART@$DIGEST \
  --certificate-identity-regexp '^https://github.com/gopal-devops-labs/shopstack-ci/\.github/workflows/helm-chart\.yml@' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

## Values

`values.schema.json` checks every value: unknown keys, a misspelled key or the tag `latest` fail before anything reaches the cluster.

| Value | Default | Description |
| --- | --- | --- |
| `image.repository` | `ghcr.io/gopal-devops-labs/shopstack-web` | Image |
| `image.tag` | `""` (the chart's `appVersion`) | Image tag; `latest` is rejected |
| `image.digest` | `""` | `sha256:...`; wins over the tag when set |
| `image.pullPolicy` | `IfNotPresent` | |
| `config.environment` | `kubernetes` | `APP_ENV` |
| `config.logLevel` | `INFO` | |
| `config.logFormat` | `json` | |
| `config.apiBaseUrl` | `http://shopstack-api:8000` | The API's Service |
| `config.apiTimeoutSeconds` | `3` | Per call to the API |
| `config.storeName` | `ShopStack` | Shown in the page header |
| `config.featurePromoBanner` | `false` | Feature flag |
| `config.showBuildInfo` | `true` | Version and git SHA in the footer |
| `service.port` | `8080` | |
| `replicaCount` | `2` | Used only when `autoscaling.enabled` is false |
| `autoscaling.enabled` | `true` | |
| `autoscaling.minReplicas` / `maxReplicas` | `2` / `3` | |
| `autoscaling.targetCPUUtilizationPercentage` | `70` | Of the CPU request |
| `autoscaling.scaleDownStabilizationSeconds` | `300` | Low load needed before scaling down |
| `rollout.enabled` | `false` | Canary mode: an Argo Rollouts `Rollout` instead of the Deployment |
| `rollout.steps` | 25%, manual pause, 50%, 60 s | Canary steps (`setWeight`, `pause`, `analysis` with `templates` and optional `args`) |
| `rollout.rollbackWindow` | `2` | Going back to one of the last N older versions skips the steps; `0` turns it off |
| `podDisruptionBudget.enabled` / `minAvailable` | `true` / `1` | |
| `resources` | requests `50m` / `96Mi`, limits `500m` / `256Mi` | |
| `preStopSleepSeconds` | `5` | Pause before SIGTERM |
| `terminationGracePeriodSeconds` | `30` | |
| `networkPolicy.enabled` | `true` | |
| `networkPolicy.ingressFrom` | `[]` (any source) | Who may call the web tier on 8080 |
| `networkPolicy.api.podSelector` | pods labeled `app.kubernetes.io/name: shopstack-api`, `component: api` | The API pods |
| `networkPolicy.api.port` | `8000` | |
| `metrics.serviceMonitor.enabled` | `false` | ServiceMonitor for `/metrics` (needs the Prometheus Operator) |
| `metrics.serviceMonitor.interval` | `""` (the Prometheus default) | Scrape interval, e.g. `30s` |
| `metrics.serviceMonitor.labels` | `{}` | Extra labels on the ServiceMonitor |
| `tests.enabled` | `true` | `helm test` pod |
| `podAnnotations` | `{}` | Extra pod annotations |

## Versions

The chart version (`version` in `Chart.yaml`) changes with every change to the chart; CI fails a pull request that changes the chart without raising it. `appVersion` is the web release the chart deploys by default.

| Chart | appVersion | Change |
| --- | --- | --- |
| 0.5.0 | 1.1.1 | Optional ServiceMonitor (`metrics.serviceMonitor`, with the Rollouts revision label); `analysis` steps get `service`, `namespace` and `canary-hash` arguments, and their shape is checked; default output unchanged |
| 0.4.2 | 1.1.1 | Comments and this README: which releases skip the canary steps (no change to rendered objects except the chart version label) |
| 0.4.1 | 1.1.1 | The pod template no longer carries the chart version label, so a chart release that doesn't change the pods doesn't restart them (or start a canary). Upgrading to 0.4.1 restarts the pods once |
| 0.4.0 | 1.1.1 | Canary mode: a rollback to one of the last 2 revisions skips the canary steps (`rollout.rollbackWindow`); output without canary mode unchanged |
| 0.3.0 | 1.1.1 | Settings move from a shared ConfigMap into the pod template (no ConfigMap object). Fixes a canary abort leaving stable pods started during the canary with the canary's settings |
| 0.2.0 | 1.1.1 | Optional canary mode (`rollout.enabled`, Argo Rollouts); default output unchanged |
| 0.1.4 | 1.1.1 | Deploys web 1.1.1 by default |
| 0.1.3 | 1.1.0 | Comments only (no change to rendered objects) |
| 0.1.2 | 1.1.0 | This README (no template change) |
| 0.1.1 | 1.1.0 | Spread each revision across nodes (`matchLabelKeys: [pod-template-hash]`) |
| 0.1.0 | 1.1.0 | First chart |
