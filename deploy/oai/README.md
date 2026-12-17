# Oai 子路径部署

沿用 /oai/ 子路径和 127.0.0.1:9510 的本机监听端口。先在隔离目录构建前端，确保资源地址使用对应前缀。

```sh
cd web-vue
VITE_BASE_PATH=/oai/ VITE_API_URL=https://creative.cheap/oai npm run build
```

将前端产物作为 web_dist 放入独立的发布上下文，并保留与目标系统匹配的登录组件。使用本目录 Dockerfile 构建应用镜像。不要将本地配置、账号、日志或备份打入镜像。

更新前备份配置和数据。部署目录保留 .env、config.json、data 和 logs，使用 OAI_IMAGE 指定镜像。启动后检查 /health、/version、管理员登录、账号列表和静态资源。回滚时恢复原镜像标签和对应版本的部署文件。
