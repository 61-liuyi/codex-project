# 智贸千川控制台

智贸千川控制台是一个基于 Python Eel 的本地桌面控制台，用于承载千川账号登录、飞书通知、日报发送、监测预警、素材库扫描、智能上素材、运行记录和全链路验收。

工程内部名称：`zhimao_qianchuan_console`

## 启动

```bat
cd /d E:\zhimao_qianchuan_console
run.bat
```

## 依赖

```bat
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m playwright install chromium
```

飞书能力使用官方 `lark-oapi` SDK：长连接接收事件、`message/reply` 回复消息、`message/create` 主动发送消息。

## 飞书机器人配置教程

1. 打开飞书开放平台，创建企业自建应用。
2. 添加机器人能力。
3. 在权限管理中开通消息发送和消息接收相关权限。
4. 在事件订阅中选择“使用长连接接收事件”。
5. 订阅事件：`im.message.receive_v1`。
6. 发布或启用应用。
7. 将机器人加入测试群，或让测试用户能私聊机器人。
8. 在智贸千川控制台打开“飞书配置”。
9. 第 1 步填写 `App ID`、`App Secret`、`Encrypt Key`、`Verification Token`，保存应用信息。
10. 第 2 步按实际完成情况勾选权限与事件订阅检查项。
11. 第 3 步点击“启动长连接”。
12. 在飞书群里发送“帮助”。
13. 控制台收到事件后，会自动提取最近消息里的群聊和发送人信息。
14. 点击“把最近群聊保存为运营群”，即可把 `chat_id` 保存为主动消息目标。
15. 点击“测试主动发送”，验证 `message/create`。
16. 点击“回复帮助说明”，验证 `message/reply`。

页面不会要求普通用户理解或手填 `message_id`、`chat_id`、`open_id`。系统收到飞书消息后会自动提取，并提供一键保存。

## 三种飞书能力

`长连接事件接收`：用于接收用户发给机器人的消息事件，事件名是 `im.message.receive_v1`。

`message/reply`：用于回复刚收到的消息，必须使用事件里的 `message_id`。用户发“帮助”“状态”“日报”等指令时，机器人用它回复。

`message/create`：用于主动发送新消息，不需要 `message_id`，需要 `receive_id_type` 和 `receive_id`。日报、预警、素材通知、系统通知都走它；兼容旧 webhook 目标。

## 飞书通知标题

```text
【智贸千川控制台｜千川日报】
【智贸千川控制台｜千川预警】
【智贸千川控制台｜素材通知】
【智贸千川控制台｜系统通知】
```

## 打包

```bat
build.bat
```

打包配置：`packaging/zhimao_qianchuan_console.spec`
