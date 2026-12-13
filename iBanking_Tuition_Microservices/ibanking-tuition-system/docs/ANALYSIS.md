# Phân tích nghiệp vụ và dữ liệu

## 1. Phạm vi và tác nhân

Người dùng iBanking có sẵn tài khoản dùng số dư để thanh toán toàn bộ một khoản học phí của sinh viên TDTU. Người nộp có thể chính là sinh viên hoặc thanh toán hộ bằng MSSV. Mỗi khoản học phí là một hóa đơn của sinh viên trong một học kỳ; số tiền lấy từ server và không được chia nhỏ.

Tác nhân chính là **Người dùng iBanking**, có thể nộp cho mình hoặc nộp hộ bằng MSSV. Sinh viên được tra cứu và nhận khoản thanh toán là đối tượng dữ liệu. Sơ đồ có bản [PNG](diagrams/usecase.png) và bản [draw.io chỉnh sửa được](diagrams/usecase.drawio).

## 2. Quy tắc và điều kiện nghiệm thu

| Mã | Quy tắc | Minh chứng cần quan sát |
|---|---|---|
| BR01 | Đăng nhập bằng username/password có sẵn | Đúng cấp JWT; sai 401; không có đăng ký hoặc email-as-login |
| BR02 | Họ tên, điện thoại, email người nộp lấy từ tài khoản đăng nhập, chỉ đọc | Màn xác nhận không có ô sửa thông tin người nộp; backend lấy payer từ JWT |
| BR03 | Nhập MSSV thì tự tra cứu sinh viên và học phí | Debounce sau nhập; phản hồi cũ không ghi đè MSSV mới |
| BR04 | Chỉ trả toàn bộ khoản học phí tồn tại, chưa PAID | Client không gửi amount; fee đã trả bị 409 |
| BR05 | Số dư >= số tiền và được kiểm tra lại khi thanh toán | Số dư bằng học phí được chấp nhận; thiếu tiền không có debit hoặc PAID |
| BR06 | Xác nhận chỉ khi đủ thông tin, hợp lệ và đồng ý điều khoản | Nút được khóa đúng; API cũng kiểm tra độc lập |
| BR07 | OTP gắn giao dịch, gửi tới email đúng người nộp, không trùng mã đang hiệu lực khác | HMAC theo transaction ID; fingerprint unique; thư đúng To |
| BR08 | OTP tối đa 5 phút, sử dụng thành công một lần | Deadline/used; replay chỉ trả kết quả cũ, không tạo debit mới |
| BR09 | Sau OTP: kiểm hợp lệ, trừ tiền, PAID, history, biên nhận và kết quả | SUCCESS có debit và paid_by cùng ID; số dư đúng; thư biên nhận đúng người nhận |
| BR10 | Đồng thời cùng tài khoản không được chi vượt số dư | Một thành công khi tổng hai khoản vượt số dư; tài khoản không âm |
| BR11 | Đồng thời cùng học phí chỉ một người thành công và bị debit | Hai số dư cuối, một ledger, một SUCCESS và fee PAID bởi người thắng |
| BR12 | Mất phản hồi không được làm trừ tiền lặp | Idempotency key, debit ledger, khôi phục cùng transaction ID |

Chính sách triển khai hỗ trợ các quy tắc: giữ chỗ 8 phút, OTP 6 chữ số, sai OTP 5 lần kết thúc giao dịch; OTP không vượt deadline giữ chỗ. Khi gửi SMTP chưa được xác nhận, worker cấp lại mã trong thời hạn cũ. Đây là cơ chế phục hồi, không có thao tác hủy thanh toán công khai.

## 3. Use Case

### 3.1. Danh mục thống nhất với sơ đồ

Ranh giới **Phân hệ đóng học phí iBanking** chứa sáu use case trong [sơ đồ UML](diagrams/usecase.png).

| Mã | Tên use case | Tác nhân tham gia | Quan hệ |
|---|---|---|---|
| UC01 | Đăng nhập | Người dùng iBanking | Use case chính |
| UC02 | Xem thông tin tài khoản và số dư | Người dùng iBanking | Use case chính |
| UC03 | Tra cứu học phí theo MSSV | Người dùng iBanking | Use case chính |
| UC04 | Thanh toán toàn bộ học phí | Người dùng iBanking | «include» UC05 |
| UC05 | Xác thực OTP | Người dùng iBanking | Được UC04 bao gồm |
| UC06 | Xem kết quả và lịch sử giao dịch | Người dùng iBanking | Use case chính |

Mũi tên nét đứt «include» đi từ UC04 đến UC05. Người dùng iBanking nhập OTP trong UC05 khi thực hiện UC04. Hệ thống tự động gửi OTP qua email trong UC05 và gửi biên nhận qua email sau khi UC04 thanh toán thành công. Đăng nhập thành công là tiền điều kiện của các thao tác được bảo vệ.

### UC01 – Đăng nhập

| Nội dung | Đặc tả |
|---|---|
| Tác nhân | Người dùng iBanking |
| Tiền điều kiện | Có tài khoản được tạo sẵn trong hệ thống |
| Kích hoạt | Người dùng nhập username/password và chọn Đăng nhập |
| Hậu điều kiện thành công | Có phiên xác thực để truy cập thông tin tài khoản và thanh toán |

Luồng chính:

1. Người dùng nhập tên đăng nhập và mật khẩu.
2. Hệ thống kiểm tra dữ liệu đầu vào, tìm tài khoản và xác minh mật khẩu đã băm.
3. Hệ thống cấp JWT có thời hạn một giờ và hiển thị thông tin tài khoản.

Luồng thay thế: thông tin sai trả 401; request sai cấu trúc trả 422; database gián đoạn trả 503. Không tạo phiên khi đăng nhập thất bại. Hệ thống không có chức năng đăng ký tài khoản mới.

### UC02 – Xem thông tin tài khoản và số dư

| Nội dung | Đặc tả |
|---|---|
| Tác nhân | Người dùng iBanking |
| Tiền điều kiện | Đã đăng nhập; JWT còn hiệu lực |
| Kích hoạt | Sau đăng nhập hoặc khi cần làm mới thông tin tài khoản |
| Hậu điều kiện thành công | Hiển thị thông tin và số dư hiện tại của chính người đăng nhập |

Luồng chính:

1. Hệ thống xác định người dùng từ JWT.
2. Hệ thống lấy họ tên, số điện thoại, email, tài khoản mặc định và số dư khả dụng.
3. Giao diện hiển thị thông tin; các trường người nộp trên màn thanh toán chỉ đọc.

Luồng thay thế: phiên không hợp lệ trả 401; không tìm thấy thông tin trả 404; lỗi dịch vụ trả 503. Thông tin người nộp không được lấy từ dữ liệu tùy ý do trình duyệt gửi lên.

### UC03 – Tra cứu học phí theo MSSV

| Nội dung | Đặc tả |
|---|---|
| Tác nhân | Người dùng iBanking |
| Tiền điều kiện | Đã đăng nhập |
| Kích hoạt | Người dùng nhập hoặc thay đổi MSSV |
| Hậu điều kiện thành công | Hiển thị sinh viên và các khoản học phí tương ứng |

Luồng chính:

1. Người dùng nhập MSSV của mình hoặc sinh viên cần thanh toán hộ.
2. Sau khi ngừng nhập khoảng 450 ms, giao diện tự gửi yêu cầu tra cứu. Nút Tra cứu cũng có thể kích hoạt cùng thao tác.
3. Hệ thống tìm sinh viên và trả MSSV, họ tên, học kỳ, số tiền và trạng thái khoản học phí.
4. Giao diện hiển thị dữ liệu mới nhất; phản hồi cho MSSV cũ không ghi đè kết quả của MSSV hiện tại.

Luồng thay thế: MSSV không tồn tại trả 404; khoản đã PAID được hiển thị đã thanh toán và không cho thanh toán lại; dịch vụ gián đoạn hiển thị lỗi để người dùng thử lại.

### UC04 – Thanh toán toàn bộ học phí

| Nội dung | Đặc tả |
|---|---|
| Tác nhân | Người dùng iBanking |
| Tiền điều kiện | Đã đăng nhập; khoản học phí tồn tại, chưa thanh toán; số dư đủ cho toàn bộ khoản phí |
| Kích hoạt | Người dùng chọn Thanh toán tại khoản học phí đã tra cứu |
| Hậu điều kiện thành công | Số dư được trừ đúng một lần; học phí PAID; giao dịch SUCCESS và có trong lịch sử; tác vụ gửi biên nhận được thực hiện |

Luồng chính:

1. Hệ thống lấy người nộp từ JWT và số tiền từ Tuition Service, tạo hoặc khôi phục giao dịch theo idempotency key.
2. Hệ thống giữ chỗ độc quyền khoản học phí và hiển thị ba nhóm thông tin: người nộp; sinh viên/học phí; số dư, số tiền và điều khoản.
3. Người dùng kiểm tra, đồng ý điều khoản và chọn Gửi OTP qua email. Nút chỉ khả dụng khi thông tin, số dư và thời hạn hợp lệ.
4. Hệ thống thực hiện UC05 để gửi OTP qua email và xác thực mã người dùng nhập.
5. Sau OTP hợp lệ, hệ thống kiểm tra lại chủ giao dịch, trạng thái học phí và số dư; chuyển sang xử lý thanh toán.
6. User Service trừ tiền bằng local transaction và khóa dòng; debit ledger ngăn cùng transaction ID bị trừ lần hai.
7. Tuition Service cập nhật khoản phí thành PAID bởi đúng giao dịch đang giữ chỗ.
8. Payment Service lưu SUCCESS và thời điểm hoàn tất; giao diện làm mới số dư, học phí, lịch sử và hiển thị kết quả.
9. Sau khi giao dịch chuyển SUCCESS, hệ thống gửi biên nhận qua SMTP và ghi nhận thời điểm gửi.

Luồng thay thế và ngoại lệ:

- Học phí đã trả hoặc đang được giao dịch khác giữ: từ chối với 409; không debit cho người thua.
- Không đủ số dư, không chấp nhận điều khoản hoặc dữ liệu không hợp lệ: từ chối; không hoàn tất thanh toán.
- OTP sai/hết hạn/quá số lần: xử lý theo UC05; giao dịch chưa debit được kết thúc và giải phóng giữ chỗ theo cơ chế cleanup.
- Hai giao dịch trên cùng tài khoản vượt tổng số dư: chỉ giao dịch còn đủ số dư tại thời điểm khóa/kiểm tra được debit; số dư không âm.
- Hai tài khoản trả cùng khoản học phí: chỉ một giao dịch được giữ chỗ và thành công; người thua không bị debit.
- Mất phản hồi hoặc service gián đoạn khi đang xử lý: giữ PROCESSING và phục hồi theo transaction ID. Giao diện chưa hiển thị thành công; lỗi cần đối chiếu thủ công được đánh dấu REVIEW.

Giữ chỗ và khởi tạo giao dịch mới chỉ là trạng thái trung gian, không phải hậu điều kiện thanh toán thành công. Người dùng chỉ trả toàn bộ số tiền do server xác định.

Các bước gửi biên nhận trong UC04:

1. Hệ thống lấy email từ tài khoản người dùng và dữ liệu giao dịch SUCCESS.
2. Hệ thống gửi biên nhận gồm mã giao dịch, sinh viên, khoản học phí và số tiền.
3. Khi SMTP chấp nhận thư, hệ thống ghi `notification_sent_at`.

Nếu SMTP gián đoạn, worker thử gửi lại và giao dịch vẫn ở trạng thái SUCCESS. Nếu SMTP đã chấp nhận thư nhưng tiến trình dừng trước khi ghi nhận, người dùng có thể nhận lại biên nhận.

### UC05 – Xác thực OTP

| Nội dung | Đặc tả |
|---|---|
| Tác nhân | Người dùng iBanking |
| Tiền điều kiện | Đang trong UC04. Người dùng là chủ giao dịch, đã đồng ý điều khoản, còn đủ số dư và giữ chỗ còn hạn |
| Kích hoạt | Người dùng xác nhận gửi OTP trong UC04, sau đó nhập mã và chọn Xác nhận thanh toán |
| Hậu điều kiện thành công | OTP được chấp nhận một lần, đánh dấu đã dùng và giao dịch chuyển PROCESSING để tiếp tục UC04 |

Luồng chính:

1. Hệ thống kiểm tra điều kiện giao dịch và sinh OTP sáu chữ số gắn với transaction ID. Hệ thống bảo đảm mã không trùng OTP còn hiệu lực của giao dịch khác, lưu HMAC và fingerprint, rồi đặt hạn tối đa năm phút trong thời hạn giữ chỗ.
2. Hệ thống gửi mã, giao dịch, sinh viên và số tiền qua SMTP đến email của tài khoản iBanking. Khi SMTP chấp nhận thư, hệ thống ghi `otp_sent_at` và cho phép nhập mã.
3. Người dùng nhập OTP nhận qua email.
4. Hệ thống kiểm tra quyền sở hữu, trạng thái gửi, thời hạn, số lần nhập và HMAC của OTP theo giao dịch.
5. Hệ thống đánh dấu OTP đã dùng và chuyển giao dịch sang xử lý trong cùng local transaction được khóa.
6. Hệ thống tiếp tục bước trừ tiền/cập nhật học phí của UC04.

Luồng thay thế: OTP sai trả 422; lần sai thứ năm trả 429 và kết thúc giao dịch chưa debit; hết hạn trả 410; giao dịch không thuộc người nhập trả 403; gửi OTP chưa được xác nhận trả 503. Hai request xác thực cùng lúc hoặc request gửi lại không được tạo debit lần hai. Request lặp sau SUCCESS trả kết quả đã có theo cơ chế idempotency.

Nếu việc gửi OTP chưa được xác nhận, worker thử gửi lại bằng mã mới trong thời hạn cũ và giữ nguyên số lần nhập sai. Người dùng nhập mã trong email mới nhất. Mailpit là SMTP dùng trong bản demo cục bộ.

### UC06 – Xem kết quả và lịch sử giao dịch

| Nội dung | Đặc tả |
|---|---|
| Tác nhân | Người dùng iBanking |
| Tiền điều kiện | Đã đăng nhập |
| Kích hoạt | Mở lịch sử, chọn chi tiết giao dịch hoặc theo dõi kết quả thanh toán |
| Hậu điều kiện thành công | Người dùng thấy đúng dữ liệu giao dịch thuộc tài khoản của mình |

Luồng chính:

1. Hệ thống lấy lịch sử theo người nộp trong JWT và phân trang.
2. Người dùng xem sinh viên, học phí, số tiền, thời gian và trạng thái giao dịch.
3. Khi chọn chi tiết, hệ thống kiểm tra quyền sở hữu và trả trạng thái mới nhất.
4. Với giao dịch còn hạn ở PENDING_CONFIRM hoặc OTP_SENT, người dùng có thể tiếp tục bước xác nhận tương ứng; giao dịch PROCESSING được theo dõi đến khi có kết quả cuối.

Luồng thay thế: không có giao dịch thì hiển thị danh sách rỗng; yêu cầu giao dịch người khác trả 403; phiên hết hạn yêu cầu đăng nhập lại. SUCCESS chỉ được hiển thị khi backend đã hoàn tất cập nhật tài chính.

## 4. Dữ liệu

| Database và entity | Dữ liệu | Khóa và quan hệ |
|---|---|---|
| user_db.users | username, tên, phone, email, password_hash | UUID PK; username/phone/email unique |
| user_db.accounts | account_number, balance, is_default | FK users; tối đa một account mặc định mỗi user; balance >=0 |
| user_db.account_debits | bằng chứng debit và amount | transaction_id PK logical; FK account_id và payer_id; amount >0 |
| tuition_db.students | MSSV, tên, khoa/ngành | student_code PK |
| tuition_db.tuition_fees | sinh viên/học kỳ/amount/status/giữ chỗ/paid_by | FK student; unique(student,semester); reserved_by và paid_by unique; CHECK trạng thái giữ chỗ/PAID |
| payment_db.transactions | payer/account/fee ID, snapshot, trạng thái, deadline, email acknowledgement | unique(payer,key); một SUCCESS/fee; completed_at khớp trạng thái cuối; otp_sent_at phục hồi gửi thư |
| payment_db.otps | HMAC và fingerprint, expires_at, used, attempts | FK payment ON DELETE CASCADE; một record/payment; fingerprint unique nullable |

ERD trong `diagrams/erd.drawio` (ảnh xem nhanh `diagrams/erd.png`) thể hiện các thuộc tính và hai loại liên kết. Các đường nối trực tiếp các cột tham chiếu; bội số được ghi trên đường. Chú giải phân biệt ba vai trò: các lần thử qua tuition_fee_id, giao dịch giữ chỗ qua reserved_by_transaction_id và giao dịch đã thu qua paid_by_transaction_id. FK vật lý chỉ trong cùng database; ID xuyên service là tham chiếu logic kiểm qua API. Account_debits.payer_id có FK tới users và được vẽ riêng. SQL là nguồn định nghĩa constraint có hiệu lực; tiền là VND nguyên NUMERIC(18,0), Python int, timestamps có múi giờ UTC.

Khoản 523H0122 được seed là khoản đã thanh toán trước thời điểm mô phỏng. ID paid_by của nó là tham chiếu lịch sử ngoài các payment mới của bốn người dùng seed. Khi kiểm nhất quán các giao dịch mới, chỉ đối chiếu payment thực sự phát sinh trong phiên, không giả sử dữ liệu lịch sử đã được nhập đầy đủ từ hệ thống cũ.

## 5. Phạm vi nghiệm thu

Có đủ ba sơ đồ bắt buộc, hợp đồng REST, SQL/seed, ba service thực sự gọi API, giao diện web và hướng dẫn chạy. Nghiệm thu cả luồng thành công/lỗi và hai tình huống concurrency theo BR10/BR11. Chức năng đăng ký, nạp tiền, chuyển khoản, thanh toán một phần và hủy thanh toán không nằm trong sản phẩm này.
