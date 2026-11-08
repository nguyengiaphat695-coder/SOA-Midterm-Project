# Thiết kế Microservices và xử lý giao dịch

## 1. Service và quyền sở hữu dữ liệu

| Service | Database và role | Trách nhiệm |
|---|---|---|
| User and Account | user_db; user_service | Danh tính, JWT, profile, số dư và debit ledger |
| Tuition | tuition_db; tuition_service | Sinh viên, học phí, giữ chỗ độc quyền và PAID |
| Payment | payment_db; payment_service | Payment, OTP, điều phối, history, worker và email |

Mỗi service là một tiến trình/container FastAPI riêng, chỉ có credential database của mình. Role ứng dụng không phải superuser, không có quyền tạo DB/role và PUBLIC bị thu hồi quyền kết nối ba database. Nginx là điểm vào của web; Payment gọi API nội bộ bằng X-Service-Token, không ghi trực tiếp database của User/Tuition. PostgreSQL dùng một instance với ba database để thuận tiện demo; không có transaction SQL chung cho cả ba.

Sơ đồ `diagrams/microservices.*` phân biệt sở hữu dữ liệu với hạ tầng chung. SMTP là hệ thống hỗ trợ gửi OTP/biên nhận; mặc định dùng Mailpit trong mạng Docker, có thể thay bằng nhà cung cấp SMTP qua cấu hình. JWT được kiểm tại từng service, không dựa vào việc đã đi qua gateway.

## 2. Giao tiếp và xử lý lỗi

HTTP nội bộ có timeout 5 giây. Lỗi mạng hoặc HTTP 5xx là kết quả chưa chắc chắn, trả 503 và giữ trạng thái bền để retry. Service dùng connect_timeout 5 giây, statement_timeout 15 giây và lock_timeout 5 giây. Lỗi database không lộ câu lệnh/credential ra API, trả 503.

Các hàm endpoint là def đồng bộ; FastAPI xử lý trong thread pool. Tính đúng của tiền không dựa vào async/await hoặc khóa biến Python. Các công cụ quyết định là PostgreSQL transaction, khóa dòng, unique constraint, khóa advisory và ID không đổi khi thử lại.

Gateway không chuyển tiếp /internal; service/DB không công bố cổng riêng ra host. Gateway tra DNS Docker để theo địa chỉ container sau recreate, giữ Authorization header và đường dẫn/query gốc. Cổng web và hộp thư chỉ bind localhost. Healthcheck sẵn sàng trước khi start phụ thuộc; restart policy cho phép container tự chạy lại sau crash, còn `down` chủ động dừng chúng.

## 3. Ba lớp chống tranh chấp

**Cùng tài khoản:** User khóa account bằng SELECT FOR UPDATE, kiểm payer/account, chèn ledger theo transaction_id PK rồi UPDATE balance có điều kiện đủ tiền. Hai thay đổi trong cùng SQL transaction; 422 thiếu tiền rollback cả ledger lẫn update. Replay chỉ trả ALREADY_DEBITED khi payer, account và amount khớp.

**Cùng học phí:** Tuition khóa fee. Tối đa một payment giữ chỗ còn hạn; start/mark-paid kiểm đúng chủ. Fee PROCESSING không tự hết hạn vì có thể đã debit. Fee PAID không được release. Payment DB còn có partial unique index chỉ một SUCCESS/fee.

**Cùng yêu cầu/payment:** Header Idempotency-Key bắt buộc, 8–100 ký tự; giữ cùng key khi mất phản hồi. Khóa advisory theo payer/key tuần tự hóa lần tra cứu/tạo ban đầu; unique(payer,key) bảo vệ tại DB. Khóa advisory theo payment ID tuần tự hóa confirm/verify/get/recovery giữa nhiều tiến trình. Worker dùng try-lock; khóa tự được thả khi transaction/connection kết thúc.

## 4. Luồng tài chính và phục hồi

Luồng bình thường: INIT → PENDING_CONFIRM → OTP_SENT → PROCESSING → SUCCESS. Nhánh kết thúc: FAILED, EXPIRED; REVIEW dành cho mâu thuẫn cần kiểm tra.

1. Lưu INIT và deadline trước reserve. Worker có thể tiếp tục bằng cùng ID nếu mất phản hồi.
2. Lưu OTP dùng một lần và PROCESSING cùng một SQL transaction trước khi gọi debit.
3. Chuyển fee sang PROCESSING trước debit; retry debit theo ID đó, rồi mark-paid theo cùng ID.
4. Chỉ lưu SUCCESS sau cả debit và PAID được xác nhận. completed_at có giá trị cho kết quả cuối.
5. FAILED/EXPIRED có release_pending bền. Cleanup kiểm debit ledger trước khi release. Có ledger thì chuyển REVIEW, giữ fee để tránh thu lại khoản đã ghi nợ.
6. SUCCESS chưa gửi được biên nhận còn notification_sent_at null; worker thử gửi lại, không hoàn tiền vì lỗi email.

Đây là điều phối hoàn tất theo hướng tiếp tục, không phải distributed rollback ACID hay tự hoàn tiền. Lỗi thiếu tiền trước debit giải phóng giữ chỗ; sau debit thì tiếp tục idempotent hoặc giữ REVIEW để đối soát. Khi upstream hỏng lâu dài, PROCESSING chờ phục hồi và UI hiển thị đang xử lý.

Worker quét mỗi 3 giây; retry_after giãn các lần lỗi. Trạng thái nằm trong DB nên một worker mới có thể tiếp tục sau khi container được khởi chạy lại. Gọi lại verify sau SUCCESS trả kết quả cũ; không chấp nhận OTP lần hai hoặc tạo thêm debit.

## 5. OTP và khoảng gián đoạn SMTP

OTP 6 số sinh bằng secrets, xác minh bằng HMAC gắn payment ID. Fingerprint HMAC toàn cục có unique constraint và khóa advisory khi cấp mã để không trùng mã đang hiệu lực ở payment khác. DB không lưu plaintext; API không trả mã.

Hạn OTP = min(lần cấp + 5 phút, hạn giữ chỗ). Khi phục hồi gửi thư, còn lấy min với hạn OTP ban đầu để không kéo dài cửa sổ hiệu lực. Sai 5 lần kết thúc payment; attempts không được reset khi cấp lại sau gián đoạn.

**otp_sent_at** là xác nhận bền cho lần gửi OTP. Mã/HMAC được commit với OTP_SENT và otp_sent_at null; sau SMTP thành công mới ghi timestamp. Nếu crash trước SMTP hoặc sau SMTP nhưng trước lưu xác nhận, worker thấy null và cấp một mã mới, thu hồi hiệu lực mã cũ bằng upsert cùng payment. Người nộp dùng email mới nhất. Verify bị chặn khi gửi chưa được xác nhận.

Confirm sau khi đã gửi thành công là idempotent, không gửi thêm mã. Worker không tự tạo OTP khi người dùng chưa đồng ý điều khoản; chỉ phục hồi OTP_SENT đã có dấu terms_accepted_at. Không có một nút gửi lại hoặc chức năng ngoài đề cần người dùng quản lý.

SMTP không thể bảo đảm gửi đúng một lần qua mọi crash. Receipt dùng Message-ID cố định; OTP dùng Message-ID riêng cho từng lần cấp. Có thể có hai email qua gián đoạn, nhưng chỉ một mã hiện hành và chỉ một debit được phép có hiệu lực. Message-ID không được dùng để khẳng định SMTP exactly-once.

## 6. Đối soát và giới hạn mô phỏng

Theo cùng transaction_id, đọc payment.status/account_id/tuition_fee_id/amount; account_debits; fee.reserved_by/paid_by. SUCCESS phải có ledger đúng payer/account/amount và PAID cùng ID; số dư cuối = ban đầu trừ ledger hợp lệ. FAILED/EXPIRED không được có ledger.

REVIEW không phải thành công. Không tự mở lại fee, sửa tiền hoặc tạo yêu cầu khác để che trạng thái này; giữ dữ liệu và kiểm bước đã commit. Vận hành ngân hàng thật còn cần quản trị, giám sát, TLS, secrets riêng, đối soát và backup; đó không phải nghiệp vụ bổ sung trong bài giữa kỳ.

Nguồn kỹ thuật: PostgreSQL 15 Explicit Locking và Transaction Isolation; FastAPI Security/Response Models; tài liệu proxy và runtime options của Mailpit. Phạm vi kiểm thử và cách ghi nhận minh chứng được mô tả trong TESTING.md. Chỉ ghi PASS khi bộ kiểm thử thực sự chạy và đạt; không suy ra kết quả từ sự hiện diện của cơ chế.
