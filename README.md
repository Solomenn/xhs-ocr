# xhs-ocr

菜单栏小工具：在小红书里复制一条笔记的链接，点菜单栏图标，弹出的小窗口里就显示这条笔记的正文、每张图片，以及每张图片上识别出的文字。每段文字和每张图片旁边都有复制按钮。

读取笔记用的是 [XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader)（放在 vendor/XHS-Downloader）；识别图片上的文字用的是 macOS 自带的文字识别，在本机完成，不联网。只能在 Mac 上用。

## 安装（只做一次）

在终端里运行：

```bash
git clone --recursive https://github.com/Solomenn/xhs-ocr ~/xhs-ocr
```

## 使用

1. 在访达里打开 ~/xhs-ocr，双击 启动.command。第一次会安装 uv 和依赖，大约一两分钟。菜单栏出现图标后，可以关掉终端窗口。以后每次登录 Mac，图标都会自动出现。
2. 在小红书里点"分享 → 复制链接"，再点菜单栏图标。小窗口会读出剪贴板里的链接，自动开始提取。也可以把链接粘贴进小窗口的输入框。
3. 正文卡片右上角的两个按钮：复制全部文字（正文加上所有图片上的文字），复制正文。每张图片右上角的按钮复制这张图片；图片下面的按钮复制这张图上识别出的文字。

右键点菜单栏图标可以退出；退出后想再用，双击 启动.command。想彻底停掉、登录时也不再自动启动，双击 卸载.command。

## 更新 XHS-Downloader

小红书改了网页、读取失败时，更新 XHS-Downloader 到最新版：

```bash
cd ~/xhs-ocr && git submodule update --remote vendor/XHS-Downloader
```

## 许可证

GPL-3.0，和 XHS-Downloader 一样。
