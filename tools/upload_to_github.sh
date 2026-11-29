#!/bin/bash
# -*- coding: utf-8 -*-
# MSU2 项目一键上传 GitHub 脚本
#
# 用途：把本地仓库 MSU2_MINI_Demo_OpenSource 推送到 GitHub。
# 前提：需要一个对该仓库有「Contents: write」权限的凭据（见下方 A/B 两种模式）。
#
# 用法：
#   A) 使用 gh CLI 已登录账号（推荐）：
#        gh auth login          # 首次，勾选 repo scope
#        bash tools/upload_to_github.sh gh
#
#   B) 使用 Personal Access Token（classic，勾选 repo）：
#        GITHUB_PAT=ghp_xxx bash tools/upload_to_github.sh pat
#
# 目标仓库：https://github.com/icecity0079/MSU2_MINI_Demo_OpenSource
# 分支：main（本地 master 推送到远端 main）

set -euo pipefail

MODE="${1:-gh}"
REPO_OWNER="icecity0079"
REPO_NAME="MSU2_MINI_Demo_OpenSource"
REMOTE="https://github.com/${REPO_OWNER}/${REPO_NAME}.git"
LOCAL_DIR="$(cd "$(dirname "$0")/.." && pwd)"

echo "[上传] 本地目录: ${LOCAL_DIR}"
echo "[上传] 目标仓库: ${REMOTE}"
cd "${LOCAL_DIR}"

case "${MODE}" in
  gh)
    if ! command -v gh >/dev/null 2>&1; then
      echo "[错误] 未安装 gh CLI。请先安装或使用 pat 模式。" >&2
      exit 1
    fi
    if ! gh auth status >/dev/null 2>&1; then
      echo "[错误] gh 未登录。请先执行: gh auth login（勾选 repo scope）" >&2
      exit 1
    fi
    echo "[上传] 使用 gh CLI 凭据推送..."
    gh auth setup-git
    git push -u "${REMOTE}" master:main
    ;;
  pat)
    if [[ -z "${GITHUB_PAT:-}" ]]; then
      echo "[错误] 未设置 GITHUB_PAT。用法: GITHUB_PAT=ghp_xxx bash $0 pat" >&2
      exit 1
    fi
    echo "[上传] 使用 PAT 推送..."
    # 凭据通过 extraheader 传递，避免写入 .git/config 泄露 token
    git -c http.extraHeader="Authorization: Bearer ${GITHUB_PAT}" \
        push "${REMOTE}" master:main
    ;;
  *)
    echo "[错误] 未知模式: ${MODE}（应为 gh 或 pat）" >&2
    exit 1
    ;;
esac

echo "[完成] 上传成功: https://github.com/${REPO_OWNER}/${REPO_NAME}"
