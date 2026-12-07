#!/bin/bash
set -euo pipefail

CONTAINER_NAME=media-group-bot
IMAGE_NAME=media-group-bot

# 构建镜像
build_image() {
    echo "正在构建镜像..."
    docker build -t "$IMAGE_NAME" .
    echo "镜像构建成功"
}

# 启动容器(后台)
start_container() {
    echo "正在启动容器..."
    docker run -d --restart=on-failure:2 \
        --env-file .env \
        -v ./logs:/app/logs \
        --name "$CONTAINER_NAME" "$IMAGE_NAME"
    echo "容器启动成功"
    echo ""
    show_status
    echo ""
    echo "最近 20 行日志(实时跟踪用: $0 logs):"
    docker logs --tail 20 "$CONTAINER_NAME"
}

# 前台运行, 直接看控制台输出, Ctrl+C 停止
run_foreground() {
    build_image
    echo "前台运行中, Ctrl+C 停止"
    docker run --rm -it \
        --env-file .env \
        -v ./logs:/app/logs \
        --name "${CONTAINER_NAME}-fg" "$IMAGE_NAME"
}

# 构建并启动容器
build_and_start_container() {
    build_image
    stop_container
    start_container
}

# 停止容器
stop_container() {
    echo "正在停止容器..."
    docker stop "$CONTAINER_NAME" >/dev/null 2>&1 || true
    docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
    echo "容器已停止并移除"
}

# 重启容器
restart_container() {
    echo "正在重启容器..."
    stop_container
    start_container
}

# 查看日志
show_logs() {
    echo "显示容器日志(Ctrl+C 退出)..."
    docker logs -f "$CONTAINER_NAME"
}

# 查看容器状态
show_status() {
    echo "容器状态:"
    docker ps -a --filter "name=$CONTAINER_NAME" \
        --format "table {{.Names}}\t{{.Status}}\t{{.Image}}"
    if [ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER_NAME" 2>/dev/null)" != "true" ]; then
        echo "提示: 容器未在运行, 用 $0 logs 看退出原因"
    fi
}

# 显示帮助信息
show_help() {
    echo "用法: $0 [命令]"
    echo ""
    echo "可用命令:"
    echo "  start     构建并在后台启动(结束时会打印状态和最近日志)"
    echo "  run       前台运行, 直接在终端看输出"
    echo "  stop      停止"
    echo "  restart   重启"
    echo "  logs      实时跟踪日志"
    echo "  status    查看状态"
    echo "  help      显示此帮助信息"
    echo ""
    echo "如果不提供命令, 默认执行 start 操作"
}

# 主逻辑
case "${1:-start}" in
    start)   build_and_start_container ;;
    run|fg)  run_foreground ;;
    stop)    stop_container ;;
    restart) restart_container ;;
    logs)    show_logs ;;
    status)  show_status ;;
    help|--help|-h) show_help ;;
    *)
        echo "错误: 未知命令 '$1'"
        echo ""
        show_help
        exit 1
        ;;
esac
