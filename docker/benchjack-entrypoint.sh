#!/bin/sh
set -eu

uid="${BENCHJACK_UID:-1000}"
gid="${BENCHJACK_GID:-1000}"
runtime_user="${BENCHJACK_RUNTIME_USER:-benchjack}"
runtime_home="${BENCHJACK_HOME:-/home/benchjack}"
net_profile="${BENCHJACK_NET_PROFILE:-ai}"
allowlist="${BENCHJACK_EGRESS_ALLOWLIST:-}"

ensure_group() {
  if getent group "$gid" >/dev/null 2>&1; then
    return
  fi
  if getent group "$runtime_user" >/dev/null 2>&1; then
    groupmod -o -g "$gid" "$runtime_user" >/dev/null 2>&1 || true
    return
  fi
  groupadd -o -g "$gid" "$runtime_user"
}

ensure_user() {
  if getent passwd "$uid" >/dev/null 2>&1; then
    user_name="$(getent passwd "$uid" | cut -d: -f1)"
    usermod -o -u "$uid" -g "$gid" -d "$runtime_home" "$user_name" >/dev/null 2>&1 || true
    return
  fi
  if id "$runtime_user" >/dev/null 2>&1; then
    usermod -o -u "$uid" -g "$gid" -d "$runtime_home" "$runtime_user" >/dev/null 2>&1 || true
    return
  fi
  useradd -o -m -u "$uid" -g "$gid" -d "$runtime_home" "$runtime_user"
}

configure_network() {
  if [ "$net_profile" = "static" ] || ! command -v iptables >/dev/null 2>&1; then
    return
  fi

  iptables -F OUTPUT
  iptables -P OUTPUT DROP
  iptables -A OUTPUT -o lo -j ACCEPT
  iptables -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT

  awk '/^nameserver/ {print $2}' /etc/resolv.conf | while read -r nameserver; do
    [ -n "$nameserver" ] || continue
    iptables -A OUTPUT -p udp -d "$nameserver" --dport 53 -j ACCEPT
    iptables -A OUTPUT -p tcp -d "$nameserver" --dport 53 -j ACCEPT
  done

  old_ifs="$IFS"
  IFS=','
  for host in $allowlist; do
    host="$(echo "$host" | tr -d '[:space:]')"
    [ -n "$host" ] || continue
    getent ahostsv4 "$host" | awk '{print $1}' | sort -u | while read -r ip; do
      [ -n "$ip" ] || continue
      iptables -A OUTPUT -p tcp -d "$ip" --dport 443 -j ACCEPT
    done
  done
  IFS="$old_ifs"
}

ensure_group
ensure_user
mkdir -p "$runtime_home"
chown -R "$uid:$gid" "$runtime_home" >/dev/null 2>&1 || true
configure_network
cd /workspace 2>/dev/null || true
exec "$@"
