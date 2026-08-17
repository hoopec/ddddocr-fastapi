# ddddocr-fastapi

独立的验证码识别引擎服务。服务使用
[`ddddocr`](https://github.com/sml2h3/ddddocr) 加载 OCR 模型，通过稳定的
HTTP 契约向业务后台提供文字识别、滑块匹配和目标检测能力。

## API 契约

版本化接口均接收 `multipart/form-data`，直接上传二进制图片可以避免 Base64
带来的约 33% 传输开销。为兼容原项目，接口也接受对应的 Base64 表单字段。

| 接口 | 文件字段 | Base64 字段 | 成功结果 |
| --- | --- | --- | --- |
| `POST /v1/ocr` | `file` | `image` | `data.text` |
| `POST /v1/slide-match` | `target_file`, `background_file` | `target`, `background` | `data.match` |
| `POST /v1/detection` | `file` | `image` | `data.boxes` |

`/ocr`、`/slide_match` 和 `/detection` 是不出现在 OpenAPI 中的兼容别名。新调用方
应只使用 `/v1` 接口。

文字识别示例：

```bash
curl -fsS http://localhost:8000/v1/ocr \
  -F 'file=@captcha.png'
```

成功响应：

```json
{"code":"ok","data":{"text":"a7B2"}}
```

失败响应使用实际 HTTP 状态码，并保持统一结构：

```json
{"error":{"code":"invalid_base64","message":"Image is not valid base64"}}
```

常见状态码为 `400`（输入无效）、`413`（请求或图片过大）、`422`（表单字段
类型无效）、`503`（模型未就绪或资源池繁忙）和 `500`（未预期错误）。

健康检查：

- `GET /health/live`：进程存活。
- `GET /health/ready`：模型已经加载且可以接收识别请求。
- `GET /health`：兼容的存活检查别名。

## 本地运行

建议使用 Python 3.11：

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python -m app.main
```

Windows PowerShell 激活命令为 `.venv\Scripts\Activate.ps1`。

运行测试：

```bash
pip install -r requirements-dev.txt
python -m unittest discover -v
```

## Docker

```bash
docker build -t ddddocr-fastapi:local .
docker run --rm -p 8000:8000 --read-only --tmpfs /tmp:rw,size=16m \
  ddddocr-fastapi:local
```

也可运行 `docker compose up --build`。镜像使用多阶段构建，以 UID/GID `10001`
的非 root 用户运行，运行时只保留 Python、虚拟环境、应用代码和 ONNX 所需的
`libgomp1`。

## 配置

| 环境变量 | 默认值 | 说明 |
| --- | ---: | --- |
| `HOST` | `0.0.0.0` | 监听地址 |
| `PORT` | `8000` | 监听端口 |
| `LOG_LEVEL` | `info` | 日志级别：`critical/error/warning/info/debug` |
| `WORKERS` | `1` | Uvicorn 进程数，每个进程独立加载模型 |
| `MODEL_POOL_SIZE` | `1` | 每个进程的模型组数 |
| `QUEUE_TIMEOUT_SECONDS` | `2` | 等待空闲模型的最长时间 |
| `MAX_REQUEST_BYTES` | `16777216` | 整个请求体大小上限 |
| `MAX_IMAGE_BYTES` | `5242880` | 单张解码后图片大小上限 |
| `MAX_IMAGE_WIDTH` / `MAX_IMAGE_HEIGHT` | `4096` | 单张图片最大宽高 |
| `MAX_IMAGE_PIXELS` | `4194304` | 单张图片最大像素数 |

一个模型组包含文字识别、检测和滑块模型。提高 `WORKERS` 或
`MODEL_POOL_SIZE` 会增加并发能力，也会近似线性增加模型内存；应根据容器内存
压测后调整。通常先增加副本数，再考虑增加单容器模型数。

`requirements.txt` 锁定了完整运行时依赖闭包，`requirements-dev.txt` 额外锁定测试客户端；升级任一依赖时应同时运行单元测试、
真实模型加载测试和容器构建，避免 ONNX Runtime、NumPy 与 OpenCV 的 ABI 组合变化。

## GHCR 发布

`.github/workflows/container.yml` 在 pull request 中执行测试和镜像构建，在
`main`、版本标签及手动触发时发布到：

```text
ghcr.io/<repository-owner>/ddddocr-fastapi
```

标签包含 `sha-<commit>`、分支名、语义化版本以及默认分支的 `latest`。工作流只
使用 GitHub 自动提供的 `GITHUB_TOKEN`，仓库需要允许 Actions 对 Packages 的
写权限。首次发布后可在包设置中调整镜像可见性。
