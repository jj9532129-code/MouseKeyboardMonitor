# 鼠标键盘实时监控 - 持久化版本

## 新功能
- 统计数据保存到 `%APPDATA%\MouseKeyboardMonitor\statistics.db`（SQLite）。
- 退出程序、重启电脑后，累计次数继续保留。
- 采用批量写入数据库，减少磁盘频繁写入；内存只保存每种按键的计数缓存。
- 窗口增加“开机自动启动”勾选项，启用后写入当前 Windows 用户 Startup 文件夹；取消勾选即可关闭。
- 可手动立即保存；退出时也会保存。
- 调整窗口大小时不重建键盘控件，采用网格权重自适应，减少闪烁和卡顿。
- 统计清零前会二次确认。

## 数据位置
`%APPDATA%\MouseKeyboardMonitor\statistics.db`
如需备份，复制该文件即可。建议退出程序后复制。

## 构建 EXE
将本文件夹所有内容（包括 `.github` 隐藏目录）上传到 GitHub 仓库根目录。
进入 Actions，运行 `Build Windows EXE`，下载 `MouseKeyboardMonitor-Windows-x64` Artifact。

注意：若之前启用了开机启动，替换新版 EXE 后，建议先取消勾选再重新勾选一次，以刷新启动路径。
