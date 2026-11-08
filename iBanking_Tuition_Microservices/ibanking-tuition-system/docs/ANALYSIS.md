# Phân tích nghiệp vụ và dữ liệu

## 1. Phạm vi và tác nhân

Người dùng iBanking có sẵn tài khoản dùng số dư để thanh toán toàn bộ một khoản học phí của sinh viên TDTU. Người nộp có thể chính là sinh viên hoặc thanh toán hộ bằng MSSV. Mỗi khoản học phí là một hóa đơn của sinh viên trong một học kỳ; số tiền lấy từ server và không được chia nhỏ.

Tác nhân chính: người dùng iBanking/người nộp tiền. Tác nhân hỗ trợ: hệ thống gửi email SMTP. Sinh viên là đối tượng dữ liệu được tra cứu, không bắt buộc có tài khoản iBanking. Sơ đồ: `diagrams/usecase.png` và nguồn draw.io chỉnh sửa được trong `diagrams/usecase.drawio`.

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

Sơ đồ tổng quan có đúng tám use case UC01–UC08. Mỗi mã bên dưới xuất hiện trên một hình oval trong [Use Case Diagram](diagrams/usecase.png). Năm use case chính mô tả mục tiêu của người nộp; ba use case được bao gồm mô tả OTP và email trong thanh toán. Số tám là cách tổ chức mô hình của nhóm, không phải số lượng do đề ấn định.

| Mã | Tên use case | Tác nhân tham gia | Quan hệ |
|---|---|---|---|
| UC01 | Đăng nhập | Người nộp tiền | Use case chính |
| UC02 | Xem thông tin tài khoản và số dư | Người nộp tiền | Use case chính |
| UC03 | Tra cứu học phí theo MSSV | Người nộp tiền | Use case chính |
| UC04 | Thanh toán toàn bộ học phí | Người nộp tiền; hệ thống email hỗ trợ | Bao gồm UC06, UC07 và UC08 trong luồng thành công |
| UC05 | Xem kết quả và lịch sử giao dịch | Người nộp tiền | Use case chính |
| UC06 | Gửi OTP tới email người nộp | Hệ thống email; người nộp nhận mã | Được UC04 include |
| UC07 | Xác thực OTP | Người nộp tiền | Được UC04 include |
| UC08 | Gửi email xác nhận thành công | Hệ thống email; người nộp nhận biên nhận | Được UC04 include tại bước sau khi thanh toán thành công |

Actor người nộp đại diện người dùng có tài khoản iBanking. Hệ thống email là tác nhân hỗ trợ bên ngoài ranh giới phân hệ. Sinh viên được tra cứu là đối tượng dữ liệu; người nộp có thể thanh toán cho mình hoặc cho sinh viên khác.

Mũi tên include đi từ UC04 đến UC06/UC07/UC08. Các quan hệ này biểu diễn hành vi được bao gồm; thứ tự và điều kiện thực hiện được xác định trong đặc tả UC04. Đăng nhập thành công là tiền điều kiện cho các thao tác được bảo vệ, không cần thêm include Đăng nhập cho từng use case. Kiểm tra số dư, giữ chỗ, trừ tiền, cập nhật học phí và lưu giao dịch là các bước trong UC04.

### UC01 – Đăng nhập

| Nội dung | Đặc tả |
|---|---|
| Tác nhân | Người nộp tiền |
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
| Tác nhân | Người nộp tiền |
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
| Tác nhân | Người nộp tiền |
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
| Tác nhân | Người nộp tiền; hệ thống email hỗ trợ UC06 và UC08 |
| Tiền điều kiện | Đã đăng nhập; khoản học phí tồn tại, chưa thanh toán; số dư đủ cho toàn bộ khoản phí |
| Kích hoạt | Người dùng chọn Thanh toán tại khoản học phí đã tra cứu |
| Hậu điều kiện thành công | Số dư được trừ đúng một lần; học phí PAID; giao dịch SUCCESS và có trong lịch sử; tác vụ gửi biên nhận được thực hiện |

Luồng chính:

1. Hệ thống lấy người nộp từ JWT và số tiền từ Tuition Service, tạo hoặc khôi phục giao dịch theo idempotency key.
2. Hệ thống giữ chỗ độc quyền khoản học phí và hiển thị ba nhóm thông tin: người nộp; sinh viên/học phí; số dư, số tiền và điều khoản.
3. Người dùng kiểm tra, đồng ý điều khoản và chọn Gửi OTP qua email. Nút chỉ khả dụng khi thông tin, số dư và thời hạn hợp lệ.
4. Hệ thống thực hiện UC06, rồi người dùng thực hiện UC07.
5. Sau OTP hợp lệ, hệ thống kiểm tra lại chủ giao dịch, trạng thái học phí và số dư; chuyển sang xử lý thanh toán.
6. User Service trừ tiền bằng local transaction và khóa dòng; debit ledger ngăn cùng transaction ID bị trừ lần hai.
7. Tuition Service cập nhật khoản phí thành PAID bởi đúng giao dịch đang giữ chỗ.
8. Payment Service lưu SUCCESS và thời điểm hoàn tất; giao diện làm mới số dư, học phí, lịch sử và hiển thị kết quả.
9. Hệ thống thực hiện UC08. Nếu SMTP tạm lỗi, trạng thái tài chính đã hoàn tất được giữ; tác vụ gửi biên nhận tiếp tục được thử lại.

Luồng thay thế và ngoại lệ:

- Học phí đã trả hoặc đang được giao dịch khác giữ: từ chối với 409; không debit cho người thua.
- Không đủ số dư, không chấp nhận điều khoản hoặc dữ liệu không hợp lệ: từ chối; không hoàn tất thanh toán.
- OTP sai/hết hạn/quá số lần: xử lý theo UC07; giao dịch chưa debit được kết thúc và giải phóng giữ chỗ theo cơ chế cleanup.
- Hai giao dịch trên cùng tài khoản vượt tổng số dư: chỉ giao dịch còn đủ số dư tại thời điểm khóa/kiểm tra được debit; số dư không âm.
- Hai tài khoản trả cùng khoản học phí: chỉ một giao dịch được giữ chỗ và thành công; người thua không bị debit.
- Mất phản hồi hoặc service gián đoạn khi đang xử lý: giữ PROCESSING và phục hồi theo transaction ID. Giao diện chưa hiển thị thành công; lỗi cần đối chiếu thủ công được đánh dấu REVIEW.

Giữ chỗ và khởi tạo giao dịch mới chỉ là trạng thái trung gian, không phải hậu điều kiện thanh toán thành công. Người dùng chỉ trả toàn bộ số tiền do server xác định.

### UC05 – Xem kết quả và lịch sử giao dịch

| Nội dung | Đặc tả |
|---|---|
| Tác nhân | Người nộp tiền |
| Tiền điều kiện | Đã đăng nhập |
| Kích hoạt | Mở lịch sử, chọn chi tiết giao dịch hoặc theo dõi kết quả thanh toán |
| Hậu điều kiện thành công | Người dùng thấy đúng dữ liệu giao dịch thuộc tài khoản của mình |

Luồng chính:

1. Hệ thống lấy lịch sử theo người nộp trong JWT và phân trang.
2. Người dùng xem sinh viên, học phí, số tiền, thời gian và trạng thái giao dịch.
3. Khi chọn chi tiết, hệ thống kiểm tra quyền sở hữu và trả trạng thái mới nhất.
4. Với giao dịch còn hạn ở PENDING_CONFIRM hoặc OTP_SENT, người dùng có thể tiếp tục bước xác nhận tương ứng; giao dịch PROCESSING được theo dõi đến khi có kết quả cuối.

Luồng thay thế: không có giao dịch thì hiển thị danh sách rỗng; yêu cầu giao dịch người khác trả 403; phiên hết hạn yêu cầu đăng nhập lại. SUCCESS chỉ được hiển thị khi backend đã hoàn tất cập nhật tài chính.

### UC06 – Gửi OTP tới email người nộp

| Nội dung | Đặc tả |
|---|---|
| Tác nhân | Hệ thống email SMTP; người nộp nhận mã |
| Tiền điều kiện | Đang trong UC04; đúng chủ giao dịch; đã đồng ý điều khoản; giữ chỗ, số dư và thời hạn còn hợp lệ |
| Kích hoạt | Người nộp xác nhận gửi OTP |
| Hậu điều kiện thành công | Email chứa OTP được gửi đúng người nộp; giao dịch OTP_SENT có xác nhận gửi |

Luồng chính:

1. Hệ thống kiểm tra lại điều kiện giao dịch và sinh OTP sáu chữ số gắn transaction ID.
2. Hệ thống bảo đảm mã không trùng OTP còn hiệu lực của giao dịch khác; chỉ lưu HMAC/fingerprint, không lưu mã rõ.
3. Hệ thống đặt thời hạn tối đa năm phút và không vượt hạn giữ chỗ.
4. Hệ thống gửi email gồm OTP, mã giao dịch, sinh viên và số tiền đến email lấy từ tài khoản người nộp.
5. Sau khi SMTP chấp nhận, hệ thống lưu otp_sent_at và cho phép giao diện nhận bước nhập OTP.

Luồng thay thế: SMTP lỗi hoặc tiến trình gián đoạn để lại trạng thái gửi chưa được xác nhận; worker thử lại bằng mã mới trong thời hạn cũ, không reset số lần nhập sai. Người dùng dùng email OTP mới nhất. Mailpit là SMTP demo local; nhận thư Internet cần cấu hình provider trước khi khởi tạo dữ liệu.

### UC07 – Xác thực OTP

| Nội dung | Đặc tả |
|---|---|
| Tác nhân | Người nộp tiền |
| Tiền điều kiện | Đúng chủ giao dịch; OTP_SENT đã xác nhận gửi; OTP và giao dịch còn hạn |
| Kích hoạt | Người dùng nhập OTP và chọn Xác nhận thanh toán |
| Hậu điều kiện thành công | OTP được chấp nhận một lần, đánh dấu đã dùng và giao dịch chuyển PROCESSING để tiếp tục UC04 |

Luồng chính:

1. Người dùng nhập mã gồm sáu chữ số nhận qua email.
2. Hệ thống kiểm tra quyền sở hữu, trạng thái gửi, thời hạn, số lần nhập và HMAC của OTP theo giao dịch.
3. Hệ thống đánh dấu OTP đã dùng và chuyển giao dịch sang xử lý trong cùng local transaction được khóa.
4. Hệ thống tiếp tục bước trừ tiền/cập nhật học phí của UC04.

Luồng thay thế: OTP sai trả 422; lần sai thứ năm trả 429 và kết thúc giao dịch chưa debit; hết hạn trả 410; giao dịch không thuộc người nhập trả 403; gửi OTP chưa được xác nhận trả 503. Hai request xác thực cùng lúc hoặc request gửi lại không được tạo debit lần hai. Request lặp sau SUCCESS trả kết quả đã có theo cơ chế idempotency.

### UC08 – Gửi email xác nhận thành công

| Nội dung | Đặc tả |
|---|---|
| Tác nhân | Hệ thống email SMTP; người nộp nhận biên nhận |
| Tiền điều kiện | UC04 đã ghi nhận thanh toán tài chính thành công; số dư, học phí và lịch sử đã cập nhật |
| Kích hoạt | Giao dịch chuyển SUCCESS và chưa xác nhận gửi biên nhận |
| Hậu điều kiện thành công | Biên nhận được gửi đúng người nộp; notification_sent_at được ghi nhận |

Luồng chính:

1. Hệ thống lấy email của người nộp và dữ liệu giao dịch đã thành công.
2. Hệ thống gửi email xác nhận gồm mã giao dịch, sinh viên/học phí và số tiền.
3. Sau khi SMTP chấp nhận, hệ thống lưu thời điểm xác nhận gửi biên nhận.

Luồng thay thế: SMTP gián đoạn giữ tác vụ chưa gửi để worker thử lại; không đảo ngược giao dịch SUCCESS chỉ vì email lỗi. Nếu SMTP đã nhận thư nhưng tiến trình dừng trước khi lưu xác nhận, thư có thể được gửi lại; không tuyên bố bảo đảm đúng một email tuyệt đối. UC08 là bước bắt buộc của luồng thành công, không phải một thao tác tùy chọn để người nộp bật/tắt.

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
