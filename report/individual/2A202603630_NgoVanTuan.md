# Báo cáo cá nhân — Day18 Track3: Memory Systems for AI Agent

## Thông tin và cách tái hiện

- Họ và tên: Ngô Văn Tuấn.
- MSSV: 2A202603630.
- Repo: https://github.com/ngotuna23a/K5-L34-Track3-DAY18-NgoVanTuan-2A202603630-MemorySystems4Agent.
- Ngày kiểm chứng: 02/12/2026, GMT+7.
- Môi trường thực tế: Python 3.13.9, pytest 8.4.2, Windows 11 build 26200; không cài thêm dependency trong phiên làm bài.
- Commit code đã kiểm chứng: [`1eda7cfc574d30d41b9834c877b80288266e17ca`](https://github.com/ngotuna23a/K5-L34-Track3-DAY18-NgoVanTuan-2A202603630-MemorySystems4Agent/commit/1eda7cfc574d30d41b9834c877b80288266e17ca), phát triển từ commit nền `fab9df1fdb1654067011e421e7fe56078792d5dc`. SHA-256 của sáu file code/test nằm trong [code-sha256.txt](../../lab/results/code-sha256.txt). Báo cáo được hoàn tất ở commit kế tiếp, giữ nguyên code đã kiểm chứng; khi nộp dùng phiên bản nhánh `main` chứa cả code, log và báo cáo này.
- Cấu hình benchmark: `compact_threshold_tokens=600`, `compact_keep_messages=4`; cả hai agent luôn chạy offline. Không cần API key, GPU, Redis hoặc vector database.

Để dựng môi trường mới: dùng Python 3.11+, tạo `.venv`, kích hoạt và cài `python -m pip install -r lab/config/requirements.txt`. Từ root repo, chạy:

```powershell
python lab/tools/check_frozen.py
python lab/tools/test_lab.py lab/tests/autograder -q
python lab/tools/test_lab.py lab/tests/student -q
python lab/tools/test_lab.py -q
python lab/src/benchmark.py
python lab/src/benchmark.py
```

Các log chính được lấy trực tiếp từ stdout/stderr của các lệnh Python, lưu UTF-8 và kiểm tra exit code; không điền tay số liệu. Benchmark hai lần có output giống nhau từng byte; xem [reproducibility.txt](../../lab/results/reproducibility.txt).

## Thiết kế CP1–CP3

### Ba lớp memory

1. **Within-session:** Baseline giữ toàn bộ user/assistant messages trên RAM. Mỗi lần trả lời, agent dựng lại fact từ các user message của đúng cặp `(user_id, thread_id)`. Thread mới không có lịch sử và Baseline không tạo `User.md`.
2. **Persistent:** Advanced dùng `UserProfileStore` để lưu từng field theo dạng `- name: ...`, `- location: ...` trong `User.md` UTF-8. File là nguồn bền vững; tạo instance mới vẫn đọc được từ cùng `state_dir`.
3. **Compact:** `CompactMemoryManager` quản lý `messages`, `summary`, `compactions` riêng từng thread. Nếu tổng estimator của summary và message vượt ngưỡng, phần cũ được gộp vào summary, phần recent được giữ nguyên nội dung/thứ tự.

Các hàm nằm trong [memory_store.py](../../lab/src/memory_store.py), [agent_baseline.py](../../lab/src/agent_baseline.py) và [agent_advanced.py](../../lab/src/agent_advanced.py).

`thread_key()` serialize cả user ID và thread ID thành một JSON array, tránh ghép chuỗi gây collision. Hai user dùng cùng thread ID vẫn có context riêng. Do interface counter chỉ nhận thread ID, counter cộng các context thuộc thread ID đó nếu nhiều user dùng trùng tên; benchmark luôn phát sinh thread ID riêng cho từng conversation/câu recall.

### Estimator và hồ sơ

`estimate_tokens(text) = ceil(len(text.strip()) / 4)`; rỗng/whitespace trả 0. Hai agent dùng cùng estimator. Đây là ước lượng theo ký tự, không phải tokenizer của provider.

`path_for()` dùng SHA-256 của toàn bộ user ID làm tên thư mục: không nhận đường dẫn trực tiếp từ ID, không collision do slug hóa hoặc do filesystem Windows không phân biệt hoa/thường. Sau đó kiểm tra đường dẫn resolve vẫn nằm trong profile root. ID rỗng bị từ chối.

`read_text()` trả chuỗi rỗng khi chưa có file và bảo toàn newline. `write_text()` tạo thư mục cha; `edit_text()` thay đúng một lần xuất hiện, trả False nếu không tìm thấy; `file_size()` đo byte UTF-8 trên đĩa. `update_facts()` chỉ thay field liên quan và giữ markdown note không thuộc schema.

### Extraction, correction và response

`extract_profile_updates()` chuẩn hóa Unicode NFC, tách câu và dùng pattern cho các lời tự mô tả bằng tiếng Việt. Hỗ trợ câu có nhiều fact, favorite có nhãn, chủ ngữ được lược ở mệnh đề tiếp theo và correction dạng “không còn làm ..., giờ chuyển sang ...”. Tên/nghề/địa danh không được hardcode theo đáp án. `find_known_locations()` chỉ được dùng sau khi đã nhận diện một lời khẳng định về nơi ở.

`is_memory_query()` loại cả câu hỏi có dấu `?` lẫn yêu cầu “nhắc lại”, “tóm tắt”, “... là gì” không có dấu hỏi. Câu phủ định, giả định, đi họp/công tác/du lịch và câu đùa bị bỏ qua theo heuristic. Fact mới thay giá trị cũ cùng field; yêu cầu style mang tính bổ sung như “còn tự nhiên hơn” nối thêm vào style trước. `merge_facts()` được dùng chung để hai agent có cùng quy tắc extraction/correction.

Advanced thực hiện theo thứ tự: trích fact → cập nhật file → append user → đo prompt → sinh response → append assistant → cộng counter. Response kết hợp fact trong summary và recent user messages, rồi áp dụng hồ sơ mới nhất để fact cũ trong summary không ghi đè correction. `profile_response()` chỉ chọn các field mà câu recall hỏi tới; thiếu dữ kiện thì trả lời chưa có thông tin. Agent không đọc `expected_contains`.

### Compact và giới hạn ngân sách

`summarize_messages()` giữ các field ổn định, kế thừa field từ summary trước và cập nhật correction theo thứ tự. Ngoài fact, summary giữ tối đa 6 note khác nhau, mỗi note tối đa 120 ký tự kèm dấu lược. Assistant message không được coi là fact thật của user. Summary là một heuristic có mất thông tin, không phải giữ nguyên toàn bộ lịch sử.

Chỉ tăng `compactions` khi thực sự có message cũ được đưa vào summary. Với mặc định, 4 message recent được giữ nguyên. Ngưỡng 600 là điều kiện kích hoạt, không phải trần tuyệt đối: recent message dài hoặc summary có thể tự vượt ngưỡng. `context()` trả bản sao message để code bên ngoài không làm hỏng state.

## Hai bảng benchmark CP4

Nguồn: [benchmark.txt](../../lab/results/benchmark.txt); lần đối chiếu: [benchmark-repeat.txt](../../lab/results/benchmark-repeat.txt).

### Standard — 10 conversation, 101 lượt training, 14 câu recall

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
| --- | --- | --- | --- | --- | --- | --- |
| Baseline | 2459 | 11307 | 0.0000 | 0.000 | 0 | 0 |
| Advanced | 2665 | 18119 | 0.9286 | 4.714 | 343 | 0 |

### Long-context Stress — 1 conversation, 16 lượt training, 3 câu recall

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
| --- | --- | --- | --- | --- | --- | --- |
| Baseline | 2653 | 21632 | 0.0000 | 0.000 | 0 | 0 |
| Advanced | 2730 | 8573 | 1.0000 | 5.000 | 276 | 11 |

### Giao thức và công thức phép đo

- Mỗi suite dùng `TemporaryDirectory`; Baseline/Advanced có thư mục state riêng và nhận cùng conversation theo đúng thứ tự. Khởi tạo agent mới cho từng suite/lần chạy; hồ sơ được giữ giữa các conversation của cùng suite.
- Ngay sau mỗi conversation, hỏi recall. Mỗi câu có thread mới, không chứa training message hay câu recall trước. Metadata `expected_contains` chỉ đi vào hàm chấm trong `benchmark.py`.
- **Agent tokens only:** tổng estimator của user + assistant mỗi lượt, bao gồm lượt recall; mỗi message chỉ cộng một lần.
- **Prompt tokens processed:** cộng context thật trước khi sinh từng response. Baseline tính lịch sử đầy đủ; Advanced tính profile + summary + recent. User hiện tại đã có trong messages, không cộng thêm lần thứ hai. Không dùng system prompt trong mô phỏng này; không tính role marker hoặc overhead API.
- Chuẩn hóa answer và target bằng Unicode NFC + `casefold()`. Đặt `coverage = số target xuất hiện / tổng target`; target list rỗng cho coverage 0. Recall mỗi câu bằng 1 nếu coverage=1, 0.5 nếu 0<coverage<1, còn lại 0. Bảng lấy trung bình trên các câu recall.
- **Quality:** `Q = 4 * coverage + I(coverage > 0 và len(answer) <= 600)`, trong 0–5. Lấy trung bình Q của các câu recall; không chấm các câu acknowledgment khi training. Đây chỉ là coverage và brevity heuristic.
- **Memory growth:** tổng kích thước hồ sơ tất cả user sau suite trừ trước suite; Baseline luôn 0. **Compactions:** cộng mọi training/recall thread, không chỉ training.

Hai output benchmark giống nhau từng byte dù thread ID có namespace ngẫu nhiên, vì ID không đi vào response hay phép đếm token. Dữ liệu, thứ tự, cấu hình và state sạch quyết định kết quả.

## Phân tích và test CP5

### Recall và trade-off ngắn/dài

Baseline có recall chéo phiên 0 vì các câu hỏi dùng thread mới. Test riêng vẫn xác nhận Baseline nhớ tên trong thread cũ. Advanced đọc lại `User.md` sau khi tạo instance mới và không dùng chung dict RAM để chứng minh persistence.

Standard có 12 câu full recall và 2 câu partial: tổng `(12 + 2 * 0.5) / 14 = 0.928571`. Hai câu partial dùng style “thành bullet ngắn và có ví dụ thực tế”, trong khi phép chấm đòi đúng chuỗi “ngắn gọn”. Đây là giới hạn của substring matching, không đủ cơ sở để kết luận mô hình hiểu sai ngữ nghĩa. Không thêm đáp án kỳ vọng vào response để nâng điểm.

Trong Standard, mỗi training thread ngắn nên chưa compact ở ngưỡng mặc định. Advanced mang thêm profile ở mỗi lượt, prompt tăng 6.812 token ước lượng, tương đương **60,25%** so với Baseline; đổi lại có recall qua phiên mới. Agent tokens only cũng tăng vì các câu recall của Advanced có thông tin thay vì chỉ trả lời chưa biết.

Stress có 11 lần compact, prompt từ 21.632 xuống 8.573, giảm **13.059 token ước lượng, tương đương 60,37%**. Recall ba câu đều bằng 1. Điều này chứng minh giảm context load trên suite này, không chứng minh giữ mọi chi tiết trong hội thoại.

### Memory growth và fact sai

Profile Standard có kích thước sau từng conversation: `238, 238, 244, 297, 260, 284, 284, 284, 343, 343` byte. Kích thước có thể giảm do thay fact dài bằng fact ngắn; không append vô hạn mọi lượt. Profile Stress cuối suite là 276 byte. Baseline không ghi profile nhưng lịch sử trong RAM vẫn tăng; chỉ số memory growth theo đề chỉ đo file profile, không đo RAM, summary hay mọi file runtime.

Audit trong [diagnostics.json](../../lab/results/diagnostics.json) ghi các câu recall, response và điểm. Cả 17 câu recall đều giữ nguyên profile trước/sau khi hỏi. Correction nghề và nơi ở được ưu tiên; câu hỏi chứa địa danh cũ, chuyến đi họp và câu đùa không thay fact thật trong các test đã chạy.

### Test và lỗi đã phát hiện

Bốn test bắt buộc trong [test_agents.py](../../lab/tests/student/test_agents.py) có assertion cho:

1. Tạo/đọc/sửa `User.md`, chỉ thay một lần, đo byte và đọc lại qua store mới.
2. Hội thoại dài compact, summary giữ tên và recent messages đúng nguyên văn/thứ tự.
3. Baseline nhớ trong thread cũ nhưng quên thread mới; Advanced nhớ qua instance mới và tách user.
4. So cùng luồng dài để xác nhận prompt của Advanced nhỏ hơn Baseline và counter compact dương.

Test bổ sung kiểm tra user trùng thread ID, current message chỉ tính một lần, recall thiếu dấu hỏi không ghi đè file, correction không đổi nhầm field, Unicode NFD, nhiều field, path containment, ID khác hoa/thường, snapshot context và `keep_messages=0`. Các case dùng tên/địa danh khác dataset và state riêng qua `tmp_path`.

Các lỗi đã phát hiện và sửa:

- Đọc file theo universal newline làm CRLF chuyển thành LF sau edit: dùng `newline=""` khi đọc/ghi và kiểm tra chính xác nội dung/byte.
- “Chuyển sang làm giáo viên” bị coi là nơi ở: tách pattern nghề với pattern chuyển nơi sống, test giữ nguyên location sau đổi nghề.
- Yêu cầu “nhắc lại ... mình nuôi con gì” thiếu dấu `?` bị trích thành fact “con gì”: nhận diện query theo ý định và kiểm tra file không đổi sau recall.
- Query có phần dẫn trước “nhắc lại” không được trả lời: nhận diện từ khóa trong câu, thêm case đổi phiên rồi nhắc lại.

Kết quả cuối: [pytest-core.txt](../../lab/results/pytest-core.txt) **27 passed**; [pytest-student.txt](../../lab/results/pytest-student.txt) **24 passed**; [pytest-all.txt](../../lab/results/pytest-all.txt) **71 passed**, không có test fail/skip. Checker xác nhận **39/39 file khóa nguyên vẹn**.

### Giới hạn

Extraction dùng pattern tiếng Việt, chưa hiểu mọi câu phủ định, mỉa mai, địa danh lạ hay correction ngầm. Bỏ cả một câu khi gặp tín hiệu nhiễu có thể làm mất fact đúng đi kèm. Interests là preference dạng văn bản, chưa phân loại kỹ thuật/sinh hoạt hoàn chỉnh. Nơi ở có thể bị nhận sai nếu người dùng nói về một lần lưu trú mà không có tín hiệu tạm thời đã nhận diện.

Summary có thể mất topic news, số liệu và liên kết suy luận ngoài các field ổn định. Giữ tên trong summary và giảm prompt chưa chứng minh nhớ mọi abstraction của Stress. Profile có thể chứa fact sai nếu extraction sai; chưa có confidence threshold hay memory decay. Estimator theo ký tự và quality dựa trên substring không đo chi phí hóa đơn API hoặc chất lượng ngữ nghĩa của LLM thật. Recall vẫn có thể được điểm khi response chứa thêm thông tin sai, nên test correction còn kiểm tra giá trị cũ không xuất hiện.

## Bonus và tự đánh giá

Không thực hiện bonus confidence threshold, memory decay hoặc live mode; B1=0/3, B2=0/3, B3=0/4, tổng **0/10**. `force_offline=False` cũng không gọi provider trong triển khai này; response luôn ghi `mode=offline`.

| Tiêu chí | Tự đánh giá | Căn cứ |
| --- | --- | --- |
| C1 | 5/5 | Estimator dùng chung, ổn định, rỗng trả 0 |
| C2 | 10/10 | CRUD, bảo toàn byte, persistence và path/user isolation |
| C3 | 15/15 | Giữ recent, kế thừa summary, compact counter và giảm prompt luồng dài |
| C4 | 10/10 | Baseline đúng phạm vi nhớ và counter |
| C5 | 15/15 | Advanced đọc lại profile sau restart, prompt tính ba lớp |
| C6 | 10/10 | Correction/nhiễu/user isolation có test và audit |
| C7 | 10/10 | Đủ sáu chỉ số, công thức và phạm vi đo rõ |
| C8 | 10/10 | Recall ngay sau conversation, thread mới, state sạch, chạy lại giống nhau |
| C9 | 5/5 | Bốn test bắt buộc có assertion và thêm regression tests |
| C10 | 9/10 | Báo cáo/log và commit code đầy đủ; học viên cần tự xác nhận khả năng giải thích |
| Tổng bắt buộc tạm tự đánh giá | **99/100** | Không thay cho điểm coach/TA hoặc vấn đáp |

Không suy điểm chỉ từ số test pass. Một điểm chưa tự nhận ở C10 phản ánh khả năng tự giải thích của học viên chưa được xác nhận trong phiên tự động này. Phần code, test, log và báo cáo đã hoàn tất; học viên cần đọc lại bài và tự nộp link repo trên LMS trước deadline của lớp.

## AI, tài liệu tham khảo và khó khăn

**Khai báo AI:** OpenAI Codex hỗ trợ đọc yêu cầu, triển khai CP1–CP5, viết test, chẩn đoán lỗi, chạy lệnh kiểm chứng và soạn báo cáo này. Các số liệu đến từ lệnh thực chạy trên working tree, không phải số liệu mẫu. Học viên cần đọc lại code, tự kiểm chứng và có khả năng giải thích trước khi nộp; báo cáo không khẳng định học viên tự viết toàn bộ phần do AI hỗ trợ.

Nguồn tham khảo sử dụng: `README.md`, `docs/RULES.md`, `docs/CHECKPOINTS.md`, `docs/contracts.md`, `docs/student_guide.md`, `docs/exercises.md`, `docs/RUBRIC.md`, `docs/SUBMISSION.md`, scaffold và helper `vi_text.py` của repo. Không sao chép bài của học viên khác và không dùng dịch vụ live.

Khó khăn chính là phân biệt câu hỏi với fact khi thiếu dấu câu, tách correction khỏi giá trị cũ, và so sánh token theo cùng định nghĩa. Các quyết định cần tự giải thích được gồm: profile bền vững khác summary trong RAM; vì sao ID phải tách theo user/thread; tại sao không đếm đôi current message; vì sao Advanced tốn hơn trên thread ngắn nhưng tiết kiệm trên thread dài; và vì sao substring recall cao không tương đương hiểu ngữ nghĩa đầy đủ.
