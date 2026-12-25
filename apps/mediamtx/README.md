# MediaMTX

MediaMTX accepts an authenticated RTMP publisher at the MetalLB address of
`mediamtx-rtmp` and exposes the single `live` path as HLS through
`https://stream.akatuki-host.com/live/index.m3u8`.

## Required 1Password item

`mediamtx-rtmp-auth` is synced into the `mediamtx` namespace by the
1Password Operator. It must be a Login item with non-empty `username` and
`password` fields. The generated Secret uses the same name and these field
labels become its keys. Do not store either value in this repository.

## OBS

Use the RTMP LoadBalancer address with stream key/path `live`. Supply the
username and password from the 1Password item. Configure H.264 video, AAC-LC
audio, 30 fps, and a one-second keyframe interval.

## Operational requirements

- Configure Cloudflare Cache Rules to bypass cache for
  `stream.akatuki-host.com/*`; this cannot be expressed by the Kubernetes
  manifests.
- Do not attach Cloudflare Access to this hostname.
- RTMP access is limited to `192.168.9.0/24` in two places:
  `loadBalancerSourceRanges` on `mediamtx-rtmp` and the CiliumNetworkPolicy in
  `apps/cilium-policies/mediamtx`. The policy matches the client address, so
  `mediamtx-rtmp` must keep `externalTrafficPolicy: Local`. With `Cluster`,
  kube-proxy SNATs the connection to a node address and Cilium drops it as
  `remote-node`. Verify with `hubble observe --namespace mediamtx --port 1935`.
- `networkpolicy.yaml` covers only the HLS proxy and Metrics ingress; RTMP
  ingress is owned by the CiliumNetworkPolicy.
- The Control API has no remote NetworkPolicy exception. Metrics is available
  only to the `monitoring` namespace.

## HLS profile

The current compatibility profile uses MPEG-TS HLS with one-second segments
and seven retained segments. LL-HLS parts are intentionally disabled. Changing
the HLS profile restarts the single replica and interrupts the stream.

## HLS proxy

Cloudflare Tunnel routes HLS requests through `mediamtx-hls-proxy`. The proxy
adds an internal CDN header so MediaMTX does not require client cookies or
session query parameters on HLS child playlists and segments.

`mediamtx-hls-cdn` is synced by the 1Password Operator and must contain a
non-empty `secret` field. It is an internal routing value, not a viewer
credential. Rotate it as maintenance: update the 1Password item, wait for both
the proxy and MediaMTX Deployments to restart, then verify the public playlist.
