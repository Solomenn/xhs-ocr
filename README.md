# xhs-ocr

菜单栏小工具：在小红书或知乎里复制一个帖子的链接，点菜单栏图标，弹出的小窗口里就显示这个帖子的正文、每张图片，以及每张图片上识别出的文字。每段文字和每张图片旁边都有复制按钮。点星星收藏的帖子，可以在主界面里回看和搜索。

读取小红书笔记用的是 [XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader)（放在 vendor/XHS-Downloader）。读取知乎用 macOS 自带的网页引擎（和 Safari 同一个）在后台打开链接：专栏文章不用登录；回答要先在工具里登录一次知乎。识别图片上的文字用 DeepSeek 的 OCR 接口（每 1000 张 1.5 元）；没存 DeepSeek 的 API key，或者 DeepSeek 出错时，用 macOS 自带的文字识别，在本机完成。只能在 Mac 上用。

## 安装（只做一次）

在终端里运行：

```bash
git clone --recursive https://github.com/Solomenn/xhs-ocr ~/xhs-ocr
```

## 存 DeepSeek 的 API key（只做一次）

在终端里运行下面这行，按提示粘贴 key（输入时不显示，要粘贴两次）。key 存进 macOS 的钥匙串，不会写进任何文件：

```bash
security add-generic-password -U -s xhs-ocr-deepseek -a deepseek -w
```

存完马上生效，不用重启。不存的话，用 macOS 自带的文字识别。

## 使用

1. 在访达里打开 ~/xhs-ocr，双击 启动.command。第一次会安装 uv 和依赖，大约一两分钟。菜单栏出现图标后，可以关掉终端窗口。以后每次登录 Mac，图标都会自动出现。
2. 在小红书或知乎里复制帖子的链接，再点菜单栏图标。小窗口会读出剪贴板里的链接，自动开始提取。也可以把链接粘贴进小窗口的输入框。知乎支持回答（zhihu.com/question/…/answer/…）和专栏文章（zhuanlan.zhihu.com/p/…）。
3. 正文卡片右上角的三个按钮：收藏（星星），复制全部文字（正文加上所有图片上的文字），复制正文。每张图片右上角的按钮复制这张图片；图片下面的按钮复制这张图上识别出的文字。
4. 点小窗口输入框右边的书本图标，或者右键点菜单栏图标选"打开主界面"，打开主界面。左边是所有收藏，最新收藏的在最上面，上面的搜索框能搜标题、正文和图片上的文字；右边显示选中的帖子，右上角多了两个按钮：在浏览器里打开原帖、取消收藏。收藏存在你的 Mac 上：~/Library/Application Support/xhs-ocr/library，每个帖子一个文件夹，里面是图片和 note.json。

## 登录知乎（读知乎回答时要用，只做一次）

读知乎回答时如果提示"这条知乎内容要登录才能看"，点提示后面的"登录知乎"按钮（或者右键点菜单栏图标选"登录知乎"），在弹出的窗口里用知乎 App 扫码登录。登录成功后窗口自动关掉，小窗口重新读取刚才那个回答。登录状态保存在你的 Mac 上，以后不用再登录。

## 退出和卸载

右键点菜单栏图标可以退出；退出后想再用，双击 启动.command。想彻底停掉、登录时也不再自动启动，双击 卸载.command。

## 更新 XHS-Downloader

小红书改了网页、读取失败时，更新 XHS-Downloader 到最新版：

```bash
cd ~/xhs-ocr && git submodule update --remote vendor/XHS-Downloader
```

## 许可证

GPL-3.0，和 XHS-Downloader 一样。
