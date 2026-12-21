# 局域网发布

客户端统一从最外层 EXE 启动。检查地址为 http://192.168.110.57:8797/latest.json 。57 上的 JuliangUpdates 开机任务以 LocalService 在 D:\Harness\JuliangUpdates 运行 update_server.py，使用独立 runtime，仅提供 public 下的签名清单和哈希命名 ZIP。防火墙规则为 JuliangUpdates，仅允许 192.168.110.0/24。无目录索引及 HTTP 上传入口。

## 后续版本

使用原开发机和具备发布权限的 SSH 别名 win10-57。在项目根目录按顺序执行。先把 APP_VERSION 和复制出的新 spec 版本号改成尚未发布的更高版本，保持入口文件名不变。下面以 2.7.1 为例，每一步成功后再继续。

1. 运行 python -B -m unittest discover，确认回归通过。
2. 运行 python -m PyInstaller --log-level WARN OceanEngineMaterialRPA-v2.7.1.spec 并验证新 EXE 启动和版本。
3. 运行 python -B build_release.py。程序从 dist 下对应版本的干净构建生成 release-2.7.1。不要在 _internal 内存放额外文件。
4. 核对版本、文件清单及发布授权后，运行 python -B publish_release.py --publish 2.7.1。脚本先上传并核对各组件，最后原子替换 latest.json。不要并发发布。
5. 在一台安装了旧版自动更新客户端的电脑上重新打开，检查窗口标题和 update.log。需要回退业务功能时，用上一个稳定版代码发布更高版本号。

签名私钥仅在原开发机项目的 .auth 目录，未打包或上传。请按内部流程单独加密备份，丢失后需重新分发带新公钥的客户端。源码包本身不能发布。更新器入口保留为首次安装版本，签名协议或入口更改需要另行换装。
