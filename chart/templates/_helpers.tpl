{{/* Resource name: the release name, unless it already contains the chart name. */}}
{{- define "shopstack-web.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{/* Labels that never change for the life of a release (used in selectors). */}}
{{- define "shopstack-web.selectorLabels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{/* Standard labels on every object. */}}
{{- define "shopstack-web.labels" -}}
{{ include "shopstack-web.selectorLabels" . }}
app.kubernetes.io/version: {{ .Values.image.tag | default .Chart.AppVersion | quote }}
app.kubernetes.io/part-of: shopstack
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{/* Image reference: a digest, if set, wins over the tag. */}}
{{- define "shopstack-web.image" -}}
{{- if .Values.image.digest -}}
{{- printf "%s@%s" .Values.image.repository .Values.image.digest -}}
{{- else -}}
{{- printf "%s:%s" .Values.image.repository (.Values.image.tag | default .Chart.AppVersion) -}}
{{- end -}}
{{- end -}}

{{/* Pod security context shared by the Deployment and the test pod. */}}
{{- define "shopstack-web.podSecurityContext" -}}
runAsNonRoot: true
runAsUser: 10001
runAsGroup: 10001
fsGroup: 10001
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{- define "shopstack-web.containerSecurityContext" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities:
  drop: [ALL]
{{- end -}}

{{/* Settings from the ConfigMap. */}}
{{- define "shopstack-web.envFrom" -}}
- configMapRef:
    name: {{ include "shopstack-web.fullname" . }}
{{- end -}}

{{- define "shopstack-web.volumeMounts" -}}
- name: tmp
  mountPath: /tmp
{{- end -}}

{{- define "shopstack-web.volumes" -}}
- name: tmp
  emptyDir:
    medium: Memory
    sizeLimit: 64Mi
{{- end -}}

{{/* Pod template shared by the Deployment and the Rollout, so both run the same pods. */}}
{{- define "shopstack-web.podTemplate" -}}
metadata:
  labels:
    {{- include "shopstack-web.labels" . | nindent 4 }}
    app.kubernetes.io/component: web
  annotations:
    # A config change rolls the pods.
    checksum/config: {{ include (print $.Template.BasePath "/configmap.yaml") . | sha256sum }}
    {{- with .Values.podAnnotations }}
    {{- toYaml . | nindent 4 }}
    {{- end }}
spec:
  serviceAccountName: {{ include "shopstack-web.fullname" . }}
  automountServiceAccountToken: false
  terminationGracePeriodSeconds: {{ .Values.terminationGracePeriodSeconds }}
  securityContext:
    {{- include "shopstack-web.podSecurityContext" . | nindent 4 }}
  # Spread replicas across nodes; still schedules on a single-node cluster. matchLabelKeys spreads
  # each revision on its own: without it, old pods count during a rollout and the new ones pile up
  # on the other node. Argo Rollouts labels each revision with its own hash key.
  topologySpreadConstraints:
    - maxSkew: 1
      topologyKey: kubernetes.io/hostname
      whenUnsatisfiable: ScheduleAnyway
      matchLabelKeys:
        - {{ ternary "rollouts-pod-template-hash" "pod-template-hash" .Values.rollout.enabled }}
      labelSelector:
        matchLabels:
          {{- include "shopstack-web.selectorLabels" . | nindent 10 }}
          app.kubernetes.io/component: web
  containers:
    - name: web
      image: {{ include "shopstack-web.image" . }}
      imagePullPolicy: {{ .Values.image.pullPolicy }}
      ports:
        - name: http
          containerPort: 8080
      envFrom:
        {{- include "shopstack-web.envFrom" . | nindent 8 }}
      startupProbe:
        httpGet: { path: /healthz, port: http }
        periodSeconds: 2
        failureThreshold: 15
      livenessProbe:
        httpGet: { path: /healthz, port: http }
        periodSeconds: 10
        timeoutSeconds: 3
        failureThreshold: 3
      readinessProbe:
        # /readyz deliberately ignores the API: if the API is down, the pods stay in the
        # Service and show an "unavailable" page instead of a connection error.
        httpGet: { path: /readyz, port: http }
        periodSeconds: 5
        timeoutSeconds: 3
        failureThreshold: 2
      lifecycle:
        preStop:
          sleep:
            seconds: {{ .Values.preStopSleepSeconds }}
      resources:
        {{- toYaml .Values.resources | nindent 8 }}
      securityContext:
        {{- include "shopstack-web.containerSecurityContext" . | nindent 8 }}
      volumeMounts:
        {{- include "shopstack-web.volumeMounts" . | nindent 8 }}
  volumes:
    {{- include "shopstack-web.volumes" . | nindent 4 }}
{{- end }}
