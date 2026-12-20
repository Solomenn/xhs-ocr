# xhs-ocr

贴一个小红书链接，页面上显示这条笔记的正文、每张图片，以及每张图片上识别出的文字。每段文字和每张图片旁边都有复制按钮。

读取笔记用的是 [XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader)（放在 vendor/XHS-Downloader）；识别图片上的文字用的是 macOS 自带的文字识别，在本机完成，不联网。只能在 Mac 上用。

## 安装（只做一次）

在终端里运行：

```bash
git clone --recursive https://github.com/Solomenn/xhs-ocr ~/xhs-ocr
```

## 使用

1. 在访达里打开 ~/xhs-ocr，双击 启动.command。第一次启动会安装 uv 和依赖，大约一两分钟。
2. 浏览器自动打开页面。在小红书里点"分享 → 复制链接"，粘贴到输入框里，页面就开始提取。
3. 正文卡片右上角的两个按钮：复制全部文字（正文加上所有图片上的文字），复制正文。每张图片右上角的按钮复制这张图片；这张图片那一行最右上角的按钮复制这张图上识别出的文字。

关掉启动时弹出的终端窗口，服务就停了。

## 更新 XHS-Downloader

小红书改了网页、读取失败时，更新 XHS-Downloader 到最新版：

```bash
cd ~/xhs-ocr && git submodule update --remote vendor/XHS-Downloader
```

## 许可证

GPL-3.0，和 XHS-Downloader 一样。
