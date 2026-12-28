#!/bin/bash
# Gives the bots first call on the VM's memory, CPU and disk, and caps everything run over ssh (the watcher,
# its Codex jobs, renders, one-off scripts). Run on the VM: sudo bash deployment/bot_priority.sh
#
# Why: on 27 Dec 2026 about 20 Codex picture jobs started within three minutes and swapped the 2 GB box to a
# standstill for an hour. The kernel never killed anything, so ssh, SSM and the bot all hung until a reboot.
# With the cap, the kernel kills the biggest job in the ssh group instead and the bots don't notice.
#
# Safe to run again. No restart needed, except that OOMScoreAdjust is also written to the running processes.
set -euo pipefail

USER_ID=1000  # ubuntu: every ssh session lands in user-1000.slice
DISK=$(lsblk -ndo PKNAME "$(findmnt -no SOURCE /)")

drop_in() {  # drop_in <unit>: writes stdin to the unit's drop-in
    mkdir -p "/etc/systemd/system/$1.d"
    cat > "/etc/systemd/system/$1.d/bot-priority.conf"
}

# The cap. Swap is limited too, or a runaway job would swap forever instead of being killed. The disk limits stop
# a job that is short of memory from hogging the disk by re-reading its own program files.
drop_in "user-$USER_ID.slice" <<EOF
[Slice]
MemoryMax=700M
MemorySwapMax=400M
IOReadBandwidthMax=/dev/$DISK 60M
IOReadIOPSMax=/dev/$DISK 1500
EOF

# CPU is shared out between user.slice and system.slice, so the weight has to go here.
drop_in user.slice <<EOF
[Slice]
CPUWeight=20
EOF

# A service's MemoryMin only counts up to what its parent slice has, so system.slice needs one as well.
drop_in system.slice <<EOF
[Slice]
MemoryMin=700M
EOF

# OOMPolicy=continue: losing a Chrome render must not take the whole bot down with it.
drop_in hms-victory.service <<EOF
[Service]
MemoryMin=400M
OOMScoreAdjust=-500
OOMPolicy=continue
EOF
drop_in persona-bot.service <<EOF
[Service]
MemoryMin=200M
OOMScoreAdjust=-400
OOMPolicy=continue
EOF

systemctl daemon-reload

for pair in hms-victory:-500 persona-bot:-400; do
    pid=$(systemctl show "${pair%%:*}" -p MainPID --value)
    [ "$pid" = 0 ] || echo "${pair##*:}" > "/proc/$pid/oom_score_adj"
done

cg=/sys/fs/cgroup
for f in user.slice/user-$USER_ID.slice/memory.max user.slice/user-$USER_ID.slice/memory.swap.max \
    user.slice/user-$USER_ID.slice/io.max user.slice/cpu.weight system.slice/memory.min \
    system.slice/hms-victory.service/memory.min system.slice/persona-bot.service/memory.min; do
    echo "$f: $(cat "$cg/$f" 2>/dev/null || echo 'not set')"
done
