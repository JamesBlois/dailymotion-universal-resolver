# Dailymotion Universal Resolver

Stremio stream-only addon: nhận ID phim/tập từ Stremio, ánh xạ metadata qua TMDB
(và TVMaze làm fallback cho IMDb series ID), tìm video công khai trên Dailymotion,
xếp hạng kết quả và trích xuất progressive MP4 qua HTTP/HTTPS khi có, đồng thời giữ HLS làm phương án dự phòng.

## Cài đặt

- Manifest: https://dailymotion-universal-resolver.onrender.com/manifest.json
- Trang addon: https://dailymotion-universal-resolver.onrender.com/
- Health: https://dailymotion-universal-resolver.onrender.com/health

Trong Stremio: Addons → biểu tượng tìm kiếm / Add addon → dán URL manifest.
Có thể cài trực tiếp bằng:
`stremio://dailymotion-universal-resolver.onrender.com/manifest.json`

Đây là addon chỉ cung cấp stream, không có catalog riêng nên không tạo một danh mục
phim trong Discover. Khi mở trang chi tiết phim/tập phù hợp, Stremio mới gọi addon
để tìm stream.

## Cấu hình Render

Service dùng Docker. Environment variables:
- `TMDB_API_KEY` — bắt buộc, lấy API key từ tài khoản TMDB.
- `SEARCH_LIMIT` — số kết quả Dailymotion lấy cho mỗi truy vấn (mặc định 20).
- `MAX_STREAMS` — số stream tối đa trả về (mặc định 5).

Sau khi thêm/sửa biến môi trường, redeploy service. Endpoint `/health` phải trả
`{"ok":true,"tmdb_configured":true}`.

## Endpoint kiểm tra

- `/manifest.json`: manifest Stremio.
- `/health`: trạng thái service và xác nhận TMDB key đã được cấu hình.
- `/debug/series/{imdb_id}?season=1&episode=4`: xem từng bước resolve metadata
  và danh sách video Dailymotion đã xếp hạng; endpoint này không phát video.
- `/stream/series/{imdb_id}:1:4.json`: stream response thực tế cho Stremio.
- `/stream/movie/{imdb_id}.json`: stream response phim.

Ví dụ Japanology Plus – Shogi:
`/debug/series/tt3814338?season=1&episode=4`

Nếu debug trả `stage=metadata_lookup`, ID chưa map được qua TMDB/TVMaze.
Nếu `matches=[]`, Dailymotion search chưa tìm thấy kết quả đủ điểm.
Nếu có matches nhưng `streams=[]`, lỗi nằm ở bước lấy MP4/HLS/player metadata
hoặc video không cho phép phát từ máy chủ Render.

## Deploy trên Render

1. Kết nối repository GitHub này với Render dưới dạng Web Service.
2. Runtime: Docker; health check path: `/health`.
3. Thêm `TMDB_API_KEY` trong Environment.
4. Deploy và đợi service chuyển sang Live.
5. Kiểm tra `/health`, `/manifest.json`, rồi endpoint debug trước khi cài.

## Lưu ý

- Ghép kết quả theo tên/tập/thời lượng là heuristic, không đảm bảo mọi video là
  bản đầy đủ hoặc đúng tập.
- Dailymotion player metadata không phải API playback ổn định; giới hạn IP, vùng,
  tuổi, embed hoặc thay đổi nền tảng có thể làm HLS extraction thất bại.
- TVMaze chỉ là fallback cho mapping IMDb series; dữ liệu số tập có thể khác
  giữa các nguồn metadata.
- Chỉ sử dụng nội dung bạn có quyền truy cập; tuân thủ điều khoản Dailymotion
  và luật bản quyền tại nơi bạn sinh sống.
