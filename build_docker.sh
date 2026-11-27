#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

read_choice() {
    while true; do
        printf '%s\n' "$1"
        if ! read -r build_choice; then
            printf '输入结束，已取消。\n' >&2
            return 1
        fi
        case "$build_choice" in
            1|2) return 0 ;;
            *) printf '请输入 1 或 2。\n' ;;
        esac
    done
}

while true; do
    printf '请输入版本号（直接回车使用 latest）：\n'
    if ! read -r app_version; then
        printf '输入结束，已取消。\n' >&2
        exit 1
    fi
    app_version="${app_version:-latest}"
    if [[ "$app_version" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$ ]]; then
        break
    fi
    printf '版本号须为 1 至 128 个字母、数字、下划线、点或短横线，且不能以点或短横线开头。\n'
done

read_choice '请选择平台：1-amd64（linux服务器），2-arm64（mac服务器）'
case "$build_choice" in
    1) platform=linux/amd64; arch=amd64 ;;
    2) platform=linux/arm64; arch=arm64 ;;
esac

read_choice '是否更新依赖基础镜像？1-是，2-否'
update_deps="$build_choice"
read_choice '是否导出镜像压缩包？1-是，2-否（只生成业务镜像）'
export_archive="$build_choice"
command -v docker >/dev/null || { printf '未找到 Docker。\n' >&2; exit 1; }
docker info >/dev/null
if [ "$export_archive" = 1 ]; then
    command -v gzip >/dev/null || { printf '未找到 gzip。\n' >&2; exit 1; }
fi

deps_image="myaiagent-deps:${arch}"
app_image="myaiagent-app:${app_version}"

if [ "$update_deps" = 1 ]; then
    docker build --platform "$platform" -f dockerfile.deps \
        --build-arg PYTHON_IMAGE=python:3.12-slim -t "$deps_image" .
fi

if ! deps_platform=$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$deps_image"); then
    printf '缺少依赖镜像 %s，请重新运行并选择更新依赖基础镜像。\n' "$deps_image" >&2
    exit 1
fi
if [ "$deps_platform" != "$platform" ]; then
    printf '依赖镜像平台为 %s，与所选 %s 不一致，请更新依赖基础镜像。\n' "$deps_platform" "$platform" >&2
    exit 1
fi

production_context=$(mktemp -d)
archive_tmp=
cleanup() {
    rm -rf -- "$production_context"
    if [ -n "$archive_tmp" ]; then
        rm -f -- "$archive_tmp"
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Only the production configuration is sent to Docker.
awk '
    /^class TestConfig\(Config\):$/ { in_test = 1; classes++; next }
    in_test && /^config = TestConfig\(\) if ENV == .testing. else Config\(\)$/ {
        in_test = 0
        instances++
        print "# Production configuration"
        print "config = Config()"
        next
    }
    !in_test { print }
    END { if (classes != 1 || instances != 1) exit 1 }
' config.py > "$production_context/config.py" || {
    printf '无法生成生产配置，请检查 config.py 的 TestConfig 边界。\n' >&2
    exit 1
}

docker build --platform "$platform" -f dockerfile \
    --build-context "production_config=$production_context" \
    --build-arg "DEPS_IMAGE=$deps_image" \
    -t "$app_image" .

if [ "$export_archive" = 1 ]; then
    # 导出成功后才替换旧包，构建或导出失败时保留原文件。
    archive_tmp=$(mktemp "$PWD/.myaiagent-app.tar.gz.XXXXXX")
    docker save "$app_image" | gzip > "$archive_tmp"
    mv -f -- "$archive_tmp" "$PWD/myaiagent-app.tar.gz"
    printf '已生成压缩包：%s/myaiagent-app.tar.gz\n' "$PWD"
else
    printf '已生成业务镜像：%s（%s），未导出压缩包。\n' "$app_image" "$platform"
fi
