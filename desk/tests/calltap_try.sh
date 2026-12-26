#!/bin/bash
# 試作（calltap）と今のアプリ（audiotap）で同じ時間を録って比べる。音は毎回新しい desk/data/calltap-test/<時刻>/ に置く
set -u
D="$(cd "$(dirname "$0")/.." && pwd)/data/calltap-test/$(date +%Y%m%d-%H%M%S)"
S="${1:-30}"
mkdir -p "$D/new" "$D/old"; touch "$D/new/alive" "$D/old/alive"
open -n -g -a "$HOME/Applications/TatsukiCallTap.app" --args record "$D/new" "$S"
open -n -g -a "$HOME/Applications/TatsukiAudioTap.app" --args record "$D/old"
sleep "$S"; touch "$D/new/stop" "$D/old/stop"; sleep 3
for n in new old; do echo "== $n"; cat "$D/$n/tap.json"; echo
python3 - "$D/$n/them.pcm" <<'P'
import sys,os,array
if not os.path.exists(sys.argv[1]): sys.exit('no sound file')
b=open(sys.argv[1],'rb').read(); a=array.array('h',b[:len(b)//2*2])
secs=[max(map(abs,a[i:i+16000])) for i in range(0,len(a),16000)]
print(len(secs),'seconds, with sound:',sum(x>50 for x in secs),'loudest:',max(secs or [0]))
P
done
