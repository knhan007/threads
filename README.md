# Threads Comment Checker Pro (Web — Railway Ready)

Bản web tối ưu cho cả **Desktop** và **Mobile** (giao diện tab riêng, nút bấm cảm ứng >= 44px, stream SSE thời gian thực, giới hạn DOM 400 dòng để cuộn mượt 60fps trên điện thoại).

## Cấu trúc thư mục
- `app.py` — Backend FastAPI + Server-Sent Events (`/api/check-stream`, `/api/test-cookie`, `/api/self-test`, `/api/health`)
- `checker_core.py` — Lõi xử lý tách từ `threads_v2.py` (đã bỏ Tkinter, giữ nguyên `/embed` siêu tốc, lọc bài ngoại, xoay Cookie, cache LRU, singleflight)
- `static/index.html` — Giao diện web mobile-first tối giản, lưu Cookie an toàn trên `localStorage` của trình duyệt
- `Dockerfile`, `railway.json`, `Procfile`, `requirements.txt` — Cấu hình deploy thẳng lên Railway

## Cách đẩy lên Railway (2 phút)

### Cách 1: Qua GitHub (khuyên dùng)
1. Tạo 1 repo mới trên GitHub và đẩy toàn bộ thư mục này lên:
   ```bash
   git init
   git add .
   git commit -m "Deploy Threads Comment Checker Pro"
   git branch -M main
   git remote add origin https://github.com/<ten-cua-ban>/<repo>.git
   git push -u origin main
   ```
2. Vào [railway.app](https://railway.app) → **New Project** → **Deploy from GitHub repo** → chọn repo vừa tạo.
3. Railway sẽ tự đọc `Dockerfile` và `railway.json`, build và chạy healthcheck `/api/health`.
4. Vào tab **Settings → Networking → Generate Domain** để lấy link truy cập trên điện thoại và máy tính.

### Cách 2: Qua Railway CLI
```bash
npm i -g @railway/cli
railway login
railway init
railway up
railway domain
```

## Biến môi trường tùy chọn (Variables)
- `DEFAULT_THREADS_COOKIE`: Cookie mặc định dùng trên server khi người dùng chưa nhập Cookie ở trình duyệt (nhiều Cookie cách nhau bằng `||` hoặc xuống dòng).
- **Bảo mật:** Không nên hardcode Cookie cá nhân vào code public trên GitHub. Hãy thêm trực tiếp trong nút **Cookie** trên giao diện web (lưu ở `localStorage`) hoặc đặt trong tab **Variables** của Railway.

## Chạy thử trên máy cá nhân
```bash
pip install -r requirements.txt
uvicorn app:app --reload --port 8000
```
Mở `http://localhost:8000` (hoặc chạy tự kiểm thử: `python -c "from checker_core import run_self_tests; print(run_self_tests()[1])"`).
# threads
