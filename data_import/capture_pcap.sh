#!/usr/bin/env bash
# 对局抓包助手（只读被动采集）：start → 登录打一场 → stop
#
# 用法：
#   data_import/capture_pcap.sh start [标签] [--restart]
#   data_import/capture_pcap.sh stop
#   data_import/capture_pcap.sh status
#
# 说明：
# - 设备需已 root 且 /system/bin/tcpdump 存在（项目测试机 DEVICE_SERIAL）
# - 抓包过滤 tcp port 8195；用 -i any 覆盖 tun0/wlan0（VPN 双流）
# - 必须在**登录前**开始，才能抓到 0x1002 ACK 里的 16 字节会话 key
# - --restart：start 时先 am force-stop 游戏（保证重新登录）
# - 产物拉到 data/device/inbox/pcap/<标签>.pcap；该目录含真实昵称，禁止 push
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INBOX="$ROOT/data/device/inbox/pcap"
STATE="$INBOX/.capture_state"
DEV_FILE="/data/local/tmp/roco_capture.pcap"
PKG="${ROCO_PKG:-com.tencent.nrc}"
PORT="${ROCO_PORT:-8195}"

if ! command -v adb >/dev/null 2>&1; then
  echo "FAIL: adb 不在 PATH" >&2
  exit 1
fi

ADB=(adb)
if [[ -n "${ANDROID_SERIAL:-}" ]]; then
  ADB+=(-s "$ANDROID_SERIAL")
fi
dev() { "${ADB[@]}" "$@"; }

require_device() {
  if ! dev get-state >/dev/null 2>&1; then
    echo "FAIL: 没有 adb 设备（adb devices 看一下；可用 ANDROID_SERIAL 指定）" >&2
    exit 1
  fi
  if ! dev shell "command -v tcpdump" >/dev/null 2>&1; then
    echo "FAIL: 设备上没有 tcpdump" >&2
    exit 1
  fi
}

cmd_start() {
  local restart=0 tag=""
  local arg
  for arg in "$@"; do
    case "$arg" in
      --restart) restart=1 ;;
      *) tag="$arg" ;;
    esac
  done
  [[ -n "$tag" ]] || tag="capture_$(date +%Y%m%d_%H%M%S)"

  require_device
  mkdir -p "$INBOX"

  if [[ -f "$STATE" ]]; then
    # shellcheck disable=SC1090
    source "$STATE"
    if [[ -n "${pid:-}" ]] && dev shell "kill -0 $pid 2>/dev/null" >/dev/null 2>&1; then
      echo "FAIL: 已有抓包在跑（pid=$pid, tag=$tag）——先 stop" >&2
      exit 1
    fi
    rm -f "$STATE"
  fi

  if [[ "$restart" == "1" ]]; then
    echo "关闭游戏：$PKG"
    dev shell "am force-stop $PKG" || true
    sleep 1
  fi

  dev shell "rm -f $DEV_FILE"
  local pid
  pid="$(dev shell "nohup tcpdump -i any -s 0 -U -w $DEV_FILE 'tcp port $PORT' >/dev/null 2>&1 & echo \$!" | tr -d '\r')"
  sleep 1
  if [[ -z "$pid" ]] || ! dev shell "kill -0 $pid 2>/dev/null" >/dev/null 2>&1; then
    echo "FAIL: tcpdump 启动失败（pid=${pid:-空}）" >&2
    exit 1
  fi

  cat > "$STATE" <<EOF
pid=$pid
tag=$tag
dev_file=$DEV_FILE
started=$(date -u +%Y-%m-%dT%H:%M:%SZ)
EOF
  echo "抓包中：pid=$pid port=$PORT tag=$tag"
  echo "接下来：确认游戏完全关闭 → 启动并登录 → 进一场 PVP → 按脚本打 4 回合 → $0 stop"
}

cmd_stop() {
  if [[ ! -f "$STATE" ]]; then
    echo "FAIL: 没有进行中的抓包（$STATE 不存在）" >&2
    exit 1
  fi
  # shellcheck disable=SC1090
  source "$STATE"

  if [[ -z "${pid:-}" || -z "${tag:-}" ]]; then
    echo "FAIL: 状态文件损坏（$STATE）；直接删除后重新 start" >&2
    exit 1
  fi

  dev shell "kill -INT $pid 2>/dev/null" >/dev/null 2>&1 || true
  local i
  for i in $(seq 1 30); do
    if ! dev shell "kill -0 $pid 2>/dev/null" >/dev/null 2>&1; then
      break
    fi
    sleep 0.2
  done

  local size
  size="$(dev shell "wc -c < $dev_file 2>/dev/null" | tr -d '\r ')"
  if [[ -z "$size" || "$size" -le 24 ]]; then
    echo "FAIL: 没抓到有效包（size=${size:-0}）；保险起见删除设备临时文件" >&2
    dev shell "rm -f $dev_file" >/dev/null 2>&1 || true
    rm -f "$STATE"
    exit 1
  fi

  local out="$INBOX/$tag.pcap"
  if ! dev pull "$dev_file" "$out" >/dev/null; then
    echo "FAIL: adb pull 失败（设备文件 $dev_file 仍保留）" >&2
    exit 1
  fi
  dev shell "rm -f $dev_file" >/dev/null 2>&1 || true
  rm -f "$STATE"

  echo "OK: 已拉取 ${out}（$size bytes）"
  echo "校验：.venv/bin/python data_import/verify_stab_sample.py \"$out\" --pet <精灵名>"
}

cmd_status() {
  if [[ ! -f "$STATE" ]]; then
    echo "空闲（没有进行中的抓包）"
    return 0
  fi
  # shellcheck disable=SC1090
  source "$STATE"
  if [[ -z "${pid:-}" ]]; then
    echo "状态文件损坏（$STATE）；删除后重新 start"
    return 0
  fi
  if dev shell "kill -0 $pid 2>/dev/null" >/dev/null 2>&1; then
    local size
    size="$(dev shell "wc -c < $dev_file 2>/dev/null" | tr -d '\r ')"
    echo "抓包中：pid=$pid tag=$tag size=${size:-?} bytes"
  else
    echo "进程已退出（pid=$pid tag=$tag）；运行 $0 stop 收包"
  fi
}

cmd="${1:-}"
shift || true
case "$cmd" in
  start)  cmd_start "$@" ;;
  stop)   cmd_stop ;;
  status) cmd_status ;;
  *)
    echo "用法：$0 {start [标签] [--restart] | stop | status}" >&2
    exit 2
    ;;
esac
