#!/bin/zsh
set -eu
cd -- "$(dirname -- "$0")"
umask 077
if [[ -x /opt/homebrew/bin/python3 ]]; then
    export PATH="/opt/homebrew/bin:$PATH"
fi
export PYTHONDONTWRITEBYTECODE=1
python3 -c 'import sys; assert sys.version_info >= (3,11), "需要 Python 3.11+"'
printf 'Whyweft\n1  运行临时演示（默认）\n2  初始化本人本地库\n3  查看现有库的审核队列与同步状态\n'
read -r 'choice?选择 1、2 或 3 > '
vault="$HOME/Documents/Whyweft"
if [[ -f "$HOME/WhyweftLocal/Workspace/vcs/state.json" ]]; then
    vault="$HOME/WhyweftLocal"
fi
case "$choice" in
    ''|1) python3 demo.py ;;
    2)
        if [[ -e "$vault" && ( ! -d "$vault" || -n "$(ls -A "$vault")" ) ]]; then
            echo "目录已存在，未作修改。请参阅 README.md。"
            exit 1
        fi
        echo '只在受保护的本人账号中初始化。只同步 Brain 不代表 Documents 目录没有被其他云盘同步。'
        echo '若需另选位置，请退出并按 README.md 操作。'
        key="$HOME/.ssh/whyweft-owner"
        if [[ ! -f "$key" ]]; then
            mkdir -p "$HOME/.ssh"
            echo '请设置独立签名口令，并将密钥安全备份到本人控制的其他位置。'
            ssh-keygen -t ed25519 -C whyweft-owner -f "$key"
        fi
        WHYWEFT_OWNER_KEY="$key" python3 -m whyweft --home "$vault" init --device mac
        printf '已创建 %s 。尚未导入资料或连接外部工具。\n' "$vault" ;;
    3) python3 -m whyweft --home "$vault" status
       python3 -m whyweft --home "$vault" review ;;
    *) echo '已退出。' ;;
esac
