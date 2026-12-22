# Restore the Kubernetes client directory after Bash login startup files.
# LocalEnvironment invokes Bash as `bash -l -c`; image profiles can replace PATH.
case ":${PATH:-}:" in
  *:/opt/kubernetes-bin:*) ;;
  *) PATH="/opt/kubernetes-bin${PATH:+:${PATH}}" ;;
esac
# mise and its shims go last so they only fill in tools the image lacks.
case ":${PATH:-}:" in
  *:/opt/mise-bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/opt/mise-bin:/opt/data/home/.local/share/mise/shims" ;;
esac
export PATH
