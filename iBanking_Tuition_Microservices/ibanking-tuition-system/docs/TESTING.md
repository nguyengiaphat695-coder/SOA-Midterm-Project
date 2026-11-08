# Kiểm thử nghiệp vụ, transaction và concurrency

## 1. Các bộ kiểm thử

| Bộ | Phạm vi | Dữ liệu |
|---|---|---|
| `test-runner` | Tĩnh, hành vi, API contract, OTP, helper và tích hợp PostgreSQL bằng TestClient | Tạo/xóa database `ibk_test_*` riêng; SMTP giả lập |
| `http-tests` | HTTP qua Nginx, ba service, PostgreSQL, OTP/biên nhận SMTP/Mailpit | Thay đổi dữ liệu demo; cần seed mới |
| `test_frontend.cjs` | app.js với DOM/fetch/timer giả lập | Không phải trình duyệt/backend thật |

Khởi động ứng dụng theo README rồi chạy:

```sh
docker compose --profile test run --build --rm test-runner
```

Runner thu thập 80 bài Python: 57 bài không cần server DB và 23 bài tích hợp. Chỉ ghi toàn bộ đạt khi console thực sự báo 80 passed. Skipped không phải PASS.

Chạy toàn hệ thống trên seed mới, trước thanh toán bằng tay:

```sh
docker compose --profile test run --build --rm http-tests
```

Kết quả đầy đủ phải có `PASS CASE 1`, `PASS CASE 2`, `PASS DATABASE PROOF` và dòng cuối `ALL FULL-STACK CONCURRENCY CHECKS PASSED (HTTP + PostgreSQL + SMTP/Mailpit).`

## 2. Hai tình huống đồng thời bắt buộc

| Case | Dữ liệu ban đầu | Kết quả cần đạt |
|---|---|---|
| Một tài khoản, hai khoản phí | A có 15 triệu; hai khoản 11,5 và 9,8 triệu | Một SUCCESS, một FAILED; số dư bằng 15 triệu trừ đúng khoản thắng; một debit; phí thua UNPAID |
| Hai tài khoản, một khoản phí | B/D mỗi người 20 triệu; cùng trả khoản 8,7 triệu | Người thắng còn 11,3 triệu; người thua còn 20 triệu; học phí chỉ PAID một lần |

`test_integration.py` giữ khóa dòng bằng một connection kiểm thử, khởi động hai request qua barrier và kiểm `pg_stat_activity` thấy cả hai cùng chờ khóa trước khi thả. Nếu không thấy cạnh tranh này thì test thất bại.

`test_concurrency.py` dùng barrier để bắt đầu HTTP cùng lúc và kiểm trạng thái cuối qua API/lịch sử. Phần proof đọc trực tiếp ba database để đối chiếu payment.id = ledger.transaction_id = fee.paid_by_transaction_id; kiểm payer/account/amount, số dư chính xác, role không phải superuser, quyền CONNECT và người nhận/nội dung biên nhận.

Đối chiếu lại trên đúng bộ dữ liệu hai case đã chạy và hộp thư còn giữ:

```sh
docker compose --profile test run --build --rm http-tests python tests/test_concurrency.py --proof-only
```

Chế độ này không tạo payment mới và không chạy lại hai case. Không dùng như công cụ đối soát cho dữ liệu tùy ý. `--http-only` bỏ qua SQL/receipt proof và ghi rõ phạm vi đó.

## 3. Ma trận kiểm thử chính

| Nhóm | Nội dung |
|---|---|
| Đăng nhập/quyền | Sai mật khẩu/JWT; thông tin tài khoản; payment người khác; OTP đúng nhưng sai chủ |
| Tra cứu/điều kiện trả | MSSV không tồn tại; học phí đã trả; thiếu tiền; số dư bằng học phí; thiếu điều khoản; client gửi amount bị từ chối |
| OTP | Sai mã, hết hạn, sai năm lần, mã của giao dịch khác, ép trùng mã, deadline và sử dụng thành công một lần |
| Idempotency | Request lặp/song song; cùng key khác khoản phí; xác thực lặp; không debit lặp |
| Khôi phục | SMTP gián đoạn; mất ack debit; INIT gián đoạn; release lỗi; biên nhận lỗi; worker phục hồi |
| Consistency | Hai case cạnh tranh; số dư; ledger; PAID; lịch sử; cùng transaction ID xuyên service |

`test_otp_delivery.py` giả lập ranh giới DB/SMTP của hàm thật, không được trình bày thành việc đã kill/restart container thật.

## 4. Thao tác thủ công và giao diện

Theo luồng README: đăng nhập → MSSV tự tra cứu → thông tin/điều khoản → OTP → kết quả/lịch sử → biên nhận. Thử sai OTP, thiếu tiền với `phaminhc`, MSSV không tồn tại và khoản đã trả `523H0122`.

Tùy chọn khi máy có Node.js:

```sh
node tests/test_frontend.cjs
```

Bộ này kiểm auto lookup, phản hồi cũ, thông tin chỉ đọc, điều khoản/số dư/thời hạn, khóa nút, lỗi OTP, đổi phiên, idempotency và escape HTML. Nó dùng I/O giả lập, không thay cho thao tác web hoặc test toàn hệ thống.

## 5. Ghi nhận minh chứng

Lưu ảnh/console của lần chạy trên máy nhóm, kèm lệnh, phiên bản source, số passed/failed/skipped, dữ liệu đầu/cuối và kết quả database. Ghi đúng phạm vi: TestClient/outbox không phải Nginx/SMTP thật; bài bỏ qua không được ghi đạt.

`http-tests` tiêu thụ số dư/học phí mẫu. Sau khi lưu minh chứng, chỉ reset bằng lệnh ở README khi muốn về seed mới để demo lại. Mailpit là hộp thư local; script đọc API Mailpit không áp dụng cho SMTP Internet.
