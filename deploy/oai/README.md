# Oai 子路径部署

沿用 /oai/ 子路径和 127.0.0.1:9510 的本机监听端口。先在隔离目录构建前端，确保资源地址使用对应前缀。

```sh
cd web-vue
VITE_BASE_PATH=/oai/ VITE_API_URL=https://creative.cheap/oai npm run build
```

将前端产物作为 web_dist 放入独立的发布上下文，并保留与目标系统匹配的登录组件。使用本目录 Dockerfile 构建应用镜像。不要将本地配置、账号、日志或备份打入镜像。

更新前备份配置和数据。部署目录保留 .env、config.json、data 和 logs，使用 OAI_IMAGE 指定镜像。启动后检查 /health、/version、管理员登录、账号列表和静态资源。回滚时恢复原镜像标签和对应版本的部署文件。

## 线上协议登录代理

部署服务器必须能够访问 ChatGPT 和 Microsoft 邮件服务。如果服务器直连 ChatGPT 超时或提示 `connection refused`，在部署目录的 `.env` 中设置一个服务器实际可用的代理：

```dotenv
OAI_LOGIN_PROXY=socks5h://proxy.example.com:1080
```

也支持 `http://`、`https://` 和 `socks5://` 链接，可在 URL 中携带代理认证信息。单账号代理优先于页面统一代理，页面统一代理优先于 `OAI_LOGIN_PROXY`。保存后重新创建容器使环境变量生效。

不要在容器部署中照抄本机的 `127.0.0.1:7897`：容器内的 `127.0.0.1` 指向容器自身，不是运行代理的宿主机。线上未配置代理且直连失败时，登录结果会明确提示配置该项，而不会把网络问题误报为账号密码错误。
