# Tổng hợp thay đổi và đánh giá latency từ bản đầu đến P1

Ngày tổng hợp 2026-11-11. Phạm vi gồm bằng chứng trong workspace và các thay đổi đã trao đổi trong chat, đến run P1 `20261111-024900`.

## 1. Kết luận tổng hợp

- Database local tạo ra mức giảm latency lớn nhất trong các lần đo có thể đối chiếu. P0 remote → P0 local giảm HTTP mean khoảng 73–80% trên hai bộ smoke.
- P0 bổ sung kiểm duyệt trước khi phát, thống nhất mốc đo và telemetry. Cần giữ các invariant này. Thời gian tăng sau P0 gồm cả công việc được thực thi đúng hơn và phần thời gian được đưa vào phép đo đầy đủ hơn.
- P1 chưa chứng minh được mức tăng tốc ổn định so với P0 local. Public mean tăng 3,31%, Private mean giảm 2,32%, trong khi Private median tăng 41,60%.
- Nhánh `deterministic_price_stock` có 0/35 lượt kích hoạt trong P1 smoke. Lợi ích của đường nhanh và validator tương ứng còn chưa được đo trên tập này.
- Bottleneck đã xác định gồm reranker prediction, tool/catalog search, planner và các HTTP read Supabase. Direct SQL local và lưu lượt hiện chiếm phần nhỏ hơn.
- Toàn bộ run được khảo sát có `qualified_for_metrics=false`. Các số bên dưới phục vụ chẩn đoán, chưa xác nhận nghiệm thu KPI hoặc task success.

## 2. Các phiên bản và thay đổi

| Giai đoạn | Thay đổi chính | Phạm vi | Tác động và tình trạng |
| --- | --- | --- | --- |
| Bản đầu, trước P0 | Planner có đường phát ứng viên trước output review. Mốc latency và phần ngoài node chưa được thống nhất | Graph, API, runtime, eval | Run tham chiếu `latency-20261110-150452`, timing v1, bị gián đoạn |
| P0.1 | Planner chỉ tạo ứng viên. Output guardrail duyệt rồi phát. Phân biệt nguồn phản hồi, reset mỗi lượt, cổng phát cuối và fallback an toàn. Retry tiếp tục khi review từ chối | Planner, safety nodes, graph builder, graph runner, state/runtime | Đảm bảo nội dung bị từ chối không được đưa ra khách. Có thể tăng TTFT khi phải chờ review hoặc retry |
| P0.2 | Đồng hồ monotonic từ middleware. Hai API dùng định nghĩa chung. Brief đo đến validate/lưu bắt buộc. Tách graph/HTTP completion | Chat/session API, input/persistence nodes, trace, eval | Số đo đầy đủ hơn, v1/v2 có giới hạn đối chiếu |
| P0.3 | Collector vòng đời request, span cha/con và inclusive/exclusive, request DB metrics, ASGI completion | Middleware, runtime, telemetry, database metrics, eval | Định vị thời gian trước/sau graph và DB. Có overhead nhỏ cần phân biệt với network/DB |
| P0 remote chạy lại | Giữ P0 và đo lại đủ các lượt dự kiến bằng run ID mới | Runner, backend remote DB | Đủ 7/28 lượt trong manifest, vẫn có lỗi được runner ghi nhận |
| P0 local | Chuyển Supabase/PostgreSQL về local. Sau backup được cho phép, reset/reseed local, áp migration hiện có và căn timestamp fixture | Môi trường local, schema/data khởi tạo cho benchmark | Metadata so sánh ghi `application_code_change=false`. Thay đổi hạ tầng và dữ liệu khởi tạo có thể ảnh hưởng cache/lịch sử |
| P1.1 | Span chi tiết tool/MCP, Supabase HTTP, retrieval, embedding, Qdrant, reranker và retry/backoff. Thêm reporter ghép logical turn. Snapshot lập chỉ mục span con theo parent để giảm lượt quét | Timing, tool execution/repository, RAG/services, trace, eval | Đã có bằng chứng chẩn đoán theo thành phần và microbenchmark collector |
| P1.2 | Đường giá/tồn cho một SKU rõ ràng, identity đã giải quyết, số lượng một. Batch read còn thiếu và dùng lại evidence hợp lệ | Planner, structured_reply, tool evidence | Yêu cầu phức tạp trả về model path. Smoke hiện tại chưa kích hoạt đường nhanh |
| P1.3 | Dựng câu trả lời theo mẫu từ evidence. Guardrail dựng lại và so khớp nguyên văn để duyệt mẫu. Câu tự do tiếp tục review bằng model | Structured reply, output guardrail, state/diagnostics | Giữ cổng duyệt P0. Chưa đo được mức tiết kiệm vì 0 lượt dùng đường này |

P0 được ghi nhận tại commit `7681c4e`. P1 hiện là diff chưa commit trong workspace. Việc đặt tên P1.1–P1.3 ở đây theo các phần implementation được mô tả trong `docs/graph_flow.md`, `eval/README.md` và code hiện tại.

## 3. Quy ước đọc số liệu

- Đơn vị trong bảng latency là giây. Chênh lệch tính bằng sau trừ trước. Giá trị âm biểu thị giảm thời gian.
- Phần trăm tính từ số chưa làm tròn theo công thức `(sau / trước − 1) × 100`.
- Ghép theo `scenario_id`, `call`, `turn`. Public và Private được giữ thành hai bộ riêng.
- P95 dùng nearest-rank. Với 7 lượt, P95 trùng giá trị lớn nhất nên rất nhạy với một lượt chậm.
- Bảng ghép cặp giữ mọi execution trả về có cùng logical turn, gồm cả incomplete/export error. Không bỏ warm-up hoặc outlier khỏi thống kê chính.
- TTFT v2 từ lúc middleware nhận request đến nội dung đầu tiên được phép phát. Total v2 đến nội dung cuối cùng của phản hồi. JSON buffered có TTFT bằng Total tại mốc phản hồi sẵn sàng.
- Call Brief v2 từ nhận diện SĐT đến brief khả dụng sau freshness checks, validate và lưu bắt buộc. `null` giữ nguyên, số mẫu brief có thể ít hơn số lượt.
- HTTP là end-to-end phía runner, gồm cả phần sau nội dung cuối. Phần chênh HTTP và Total không tự động được quy hết cho DB hoặc network.
- TTFT/Total/Brief v1 và v2 có mốc khác nhau. Chỉ đối chiếu HTTP và các stage có cùng ý nghĩa khi so bản đầu với P0/P1.
- Span cha chứa span con, các tool có thể chạy song song. Tổng inclusive của nhiều span có thể lớn hơn wall-clock request.

## 4. Sổ các lần chạy

`completed_agent_turns` là trường trong manifest. Nó có thể đồng thời tồn tại với `failed_turns`, ví dụ khi backend trả kết quả nhưng export/verify trace lỗi. Hai cột này không được cộng lại thành tổng lượt.

| Run trong `runs/` | Status | Dự kiến | Attempted | Completed agent | Failed | Chưa chạy | HTTP mean | HTTP P95 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| latency-20261110-023515/baseline | blocked | 380 | 0 | 0 | 0 | 380 | — | — |
| latency-20261110-023515 | blocked | 380 | 0 | 0 | 0 | 380 | — | — |
| latency-20261110-150452 | interrupted | 380 | 185 | 183 | 32 | 195 | 25.987 | 47.510 |
| latency-smoke-20261110-024544 | blocked | 7 | 0 | 0 | 0 | 7 | — | — |
| p0-local-compare-20261111-004638\public-preflight-before-recovery | blocked | 7 | 0 | 0 | 0 | 7 | — | — |
| p0-local-private-20261111-004638 | completed | 28 | 28 | 28 | 0 | 0 | 8.349 | 17.711 |
| p0-local-public-20261111-004149 | completed | 7 | 7 | 7 | 0 | 0 | 7.863 | 13.385 |
| p0-private-20261110-01 | incomplete | 28 | 21 | 21 | 5 | 7 | 31.834 | 54.421 |
| p0-private-20261110-02 | incomplete | 28 | 22 | 22 | 3 | 6 | 30.053 | 48.998 |
| p0-private-20261110-03 | incomplete | 28 | 20 | 20 | 4 | 8 | 284.750 | 62.120 |
| p0-private-rerun-20261110-232848 | completed | 28 | 28 | 28 | 4 | 0 | 30.854 | 56.854 |
| p0-public-20261110-01 | completed | 7 | 7 | 7 | 1 | 0 | 40.537 | 57.862 |
| p0-public-20261110-02 | completed | 7 | 7 | 7 | 1 | 0 | 33.671 | 55.941 |
| p0-public-20261110-03 | incomplete | 7 | 4 | 4 | 1 | 3 | 38.517 | 73.638 |
| p0-public-rerun-20261110-232848 | completed | 7 | 7 | 7 | 1 | 0 | 39.828 | 71.857 |
| p0-server-20261110\public-before-resume | incomplete | 7 | 4 | 4 | 1 | 3 | 38.517 | 73.638 |
| p0-server-20261110/public-resume-blocked | blocked | 7 | 0 | 0 | 0 | 7 | — | — |
| p1-local-private-20261111-024900 | completed | 28 | 28 | 28 | 0 | 0 | 8.156 | 15.689 |
| p1-local-public-20261111-024900 | completed | 7 | 7 | 7 | 0 | 0 | 8.123 | 17.129 |

Các run `-01`, `-02`, `-03`, `public-before-resume` và preflight là bằng chứng lịch sử riêng. Không gộp chúng thành một cohort độc lập vì có thể lặp cùng logical turn và khác trạng thái hệ thống.

## 5. Bản đầu → P0 remote

Run bản đầu `latency-20261110-150452` dự kiến 380 lượt, attempted 185, có 183 completed agent turns và 195 lượt chưa chạy. Diagnostics có 183 execution trả về. HTTP trên 183 execution có mean 25,987 s, median 21,891 s, P95 47,510 s. Trace export chỉ có 154 bản ghi, TTFT/Total v1 mean 18,260 s và P95 40,440 s. Hai nhóm mẫu này khác nhau.

Private smoke có 27 logical turn ghép được với bản đầu. Một lượt trong bộ 28 không có execution tương ứng ở bản đầu. Public SAMPLE-01 không có logical turn chung với run đầu.

| Metric | n trước/sau | Trước (s) | Sau (s) | Sau − trước |
| --- | --- | --- | --- | --- |
| HTTP mean | 27/27 | 28.639 | 30.915 | +2.276 s (+7.95%) |
| HTTP median | 27/27 | 23.308 | 26.246 | +2.938 s (+12.61%) |
| HTTP P95 | 27/27 | 54.424 | 56.854 | +2.430 s (+4.46%) |

HTTP tăng trên nhóm 27 lượt sau P0. Chưa thể tách riêng mức tăng do chờ review, retry, DB hay biến thiên model chỉ bằng so sánh này. Mốc TTFT/Total/Brief thay đổi nên không tính phần trăm tăng giảm giữa v1 và v2.

Chi phí review 0,8–1,3 s và phần Brief thêm 2,5–3,2 s trong kế hoạch ban đầu là ước lượng trước triển khai. Chúng không được dùng làm mức tăng đã đo hoặc nguyên nhân định lượng của run này.

Các run P0 bị gián đoạn có outlier HTTP tới 5035,952 s theo bản ghi xác minh cũ. Cần giữ để chẩn đoán timeout/planning budget và lỗi export, nhưng không dùng mức trung bình đó để tuyên bố local tăng tốc hàng chục lần.

## 6. P0 remote → P0 local

Hai cặp có đủ 7 Public và 28 Private logical turn. Reporter xác nhận cùng timing protocol, config, stream, models, reference và scenario hashes. Remote rerun vẫn ghi 1 failed turn ở Public và 4 ở Private, local ghi 0. So sánh bao gồm các execution đó.

### 6.1. Public

| Metric | n trước/sau | Trước (s) | Sau (s) | Sau − trước |
| --- | --- | --- | --- | --- |
| HTTP mean | 7/7 | 39.828 | 7.863 | -31.965 s (-80.26%) |
| HTTP median | 7/7 | 41.437 | 7.676 | -33.761 s (-81.48%) |
| HTTP P95 | 7/7 | 71.857 | 13.385 | -58.472 s (-81.37%) |
| TTFT mean | 7/7 | 30.724 | 7.745 | -22.980 s (-74.79%) |
| TTFT median | 7/7 | 34.838 | 7.564 | -27.273 s (-78.29%) |
| TTFT P95 | 7/7 | 64.229 | 13.230 | -51.000 s (-79.40%) |
| Total mean | 7/7 | 30.724 | 7.745 | -22.980 s (-74.79%) |
| Total median | 7/7 | 34.838 | 7.564 | -27.273 s (-78.29%) |
| Total P95 | 7/7 | 64.229 | 13.230 | -51.000 s (-79.40%) |
| Call Brief mean | 2/2 | 28.852 | 1.582 | -27.270 s (-94.52%) |
| Call Brief median | 2/2 | 28.852 | 1.582 | -27.270 s (-94.52%) |
| Call Brief P95 | 2/2 | 32.800 | 1.693 | -31.107 s (-94.84%) |

### 6.2. Private

| Metric | n trước/sau | Trước (s) | Sau (s) | Sau − trước |
| --- | --- | --- | --- | --- |
| HTTP mean | 28/28 | 30.854 | 8.349 | -22.505 s (-72.94%) |
| HTTP median | 28/28 | 26.670 | 4.443 | -22.227 s (-83.34%) |
| HTTP P95 | 28/28 | 56.854 | 17.711 | -39.143 s (-68.85%) |
| TTFT mean | 28/28 | 22.978 | 8.145 | -14.832 s (-64.55%) |
| TTFT median | 28/28 | 15.943 | 4.203 | -11.740 s (-73.64%) |
| TTFT P95 | 28/28 | 48.326 | 17.476 | -30.850 s (-63.84%) |
| Total mean | 28/28 | 22.978 | 8.145 | -14.832 s (-64.55%) |
| Total median | 28/28 | 15.943 | 4.203 | -11.740 s (-73.64%) |
| Total P95 | 28/28 | 48.326 | 17.476 | -30.850 s (-63.84%) |
| Call Brief mean | 6/6 | 12.847 | 0.592 | -12.255 s (-95.39%) |
| Call Brief median | 6/6 | 8.775 | 0.375 | -8.400 s (-95.72%) |
| Call Brief P95 | 6/6 | 24.259 | 1.375 | -22.885 s (-94.33%) |

### 6.3. Đối chiếu DB metrics theo request

| Bộ | Metric trung bình/lượt | Remote (s) | Local (s) | Thay đổi |
| --- | --- | --- | --- | --- |
| Public | SQL query duration | 16.621 | 0.110 | -16.510 s (-99.34%) |
| Public | DB checkout duration | 8.137 | 0.027 | -8.110 s (-99.67%) |
| Private | SQL query duration | 12.151 | 0.177 | -11.973 s (-98.54%) |
| Private | DB checkout duration | 5.895 | 0.045 | -5.850 s (-99.23%) |

Giảm mạnh SQL duration và checkout phù hợp với việc loại bỏ độ trễ đường truyền đến DB remote. Các duration DB có thể chồng nhau, nên không cộng chúng hoặc trừ trực tiếp khỏi HTTP để suy ra phần còn lại.

Đây là mức cải thiện quan sát khi đổi môi trường. Reset/reseed, cache, dữ liệu phiên và điều kiện chạy chưa được kiểm soát như một thí nghiệm lặp nhiều lần. Có cơ sở giữ local làm môi trường benchmark phát triển, còn kết quả triển khai nhóm/production phải đo ở topology thực dùng.

## 7. P0 local → P1 local

Hai cặp tiếp tục khớp đủ sáu nhóm comparability đã nêu. Cả P0 local và P1 local có đủ 35 execution hoàn tất, không có failed/unexecuted theo manifest. Kết quả P1 này không thiếu lượt do gián đoạn thực thi.

### 7.1. Public

| Metric | n trước/sau | Trước (s) | Sau (s) | Sau − trước |
| --- | --- | --- | --- | --- |
| HTTP mean | 7/7 | 7.863 | 8.123 | +0.260 s (+3.31%) |
| HTTP median | 7/7 | 7.676 | 6.707 | -0.969 s (-12.62%) |
| HTTP P95 | 7/7 | 13.385 | 17.129 | +3.744 s (+27.97%) |
| TTFT mean | 7/7 | 7.745 | 7.975 | +0.230 s (+2.98%) |
| TTFT median | 7/7 | 7.564 | 6.619 | -0.945 s (-12.50%) |
| TTFT P95 | 7/7 | 13.230 | 16.972 | +3.742 s (+28.29%) |
| Total mean | 7/7 | 7.745 | 7.975 | +0.230 s (+2.98%) |
| Total median | 7/7 | 7.564 | 6.619 | -0.945 s (-12.50%) |
| Total P95 | 7/7 | 13.230 | 16.972 | +3.742 s (+28.29%) |
| Call Brief mean | 2/2 | 1.582 | 2.926 | +1.344 s (+84.94%) |
| Call Brief median | 2/2 | 1.582 | 2.926 | +1.344 s (+84.94%) |
| Call Brief P95 | 2/2 | 1.693 | 4.269 | +2.576 s (+152.14%) |

### 7.2. Private

| Metric | n trước/sau | Trước (s) | Sau (s) | Sau − trước |
| --- | --- | --- | --- | --- |
| HTTP mean | 28/28 | 8.349 | 8.156 | -0.194 s (-2.32%) |
| HTTP median | 28/28 | 4.443 | 6.292 | +1.849 s (+41.60%) |
| HTTP P95 | 28/28 | 17.711 | 15.689 | -2.022 s (-11.42%) |
| TTFT mean | 28/28 | 8.145 | 7.952 | -0.193 s (-2.38%) |
| TTFT median | 28/28 | 4.203 | 6.161 | +1.958 s (+46.59%) |
| TTFT P95 | 28/28 | 17.476 | 15.409 | -2.067 s (-11.83%) |
| Total mean | 28/28 | 8.145 | 7.952 | -0.193 s (-2.38%) |
| Total median | 28/28 | 4.203 | 6.161 | +1.958 s (+46.59%) |
| Total P95 | 28/28 | 17.476 | 15.409 | -2.067 s (-11.83%) |
| Call Brief mean | 6/6 | 0.592 | 1.407 | +0.815 s (+137.54%) |
| Call Brief median | 6/6 | 0.375 | 0.632 | +0.257 s (+68.37%) |
| Call Brief P95 | 6/6 | 1.375 | 4.318 | +2.943 s (+214.12%) |

### 7.3. Phân bố, từng scenario và độ nhạy với lượt chậm

| Bộ | Ghép cặp | Nhanh hơn | Chậm hơn | Bằng nhau |
| --- | --- | --- | --- | --- |
| Public | 7 | 3 | 4 | 0 |
| Private | 28 | 13 | 15 | 0 |

| Scenario | n | P0 mean | P1 mean | Thay đổi |
| --- | --- | --- | --- | --- |
| SC-028 | 10 | 3.480 | 4.124 | +0.644 s (+18.50%) |
| SC-050 | 8 | 8.541 | 9.861 | +1.320 s (+15.45%) |
| SC-052 | 10 | 13.065 | 10.824 | -2.242 s (-17.16%) |

Lượt `SC-052 / call_1 / turn 3` giảm từ 57,032 xuống 40,595 s, tiết kiệm 16,437 s. Xét riêng 27 lượt còn lại, HTTP mean tăng từ 6,546 lên 6,955 s, tương đương +6,23%. Đây là phân tích độ nhạy bổ sung. Thống kê chính vẫn giữ đủ 28 lượt.

Private P95 giảm nhưng median tăng. Vì vậy, mức giảm mean 2,32% chưa thể đại diện cho cải thiện ổn định trên lượt thông thường.

### 7.4. Thời gian từng stage

Các giá trị là trung bình mỗi lượt từ `phase_latency_ms`, chuyển sang giây. `planner_ms` nằm trong `plan_step`.

| Stage | Public P0 → P1 | Delta Public | Private P0 → P1 | Delta Private |
| --- | --- | --- | --- | --- |
| plan_step | 4.018 → 3.071 | -0.947 s (-23.57%) | 3.707 → 3.143 | -0.564 s (-15.21%) |
| planner_ms | 3.969 → 3.020 | -0.949 s (-23.92%) | 3.538 → 2.990 | -0.548 s (-15.49%) |
| tools | 1.283 → 2.284 | +1.001 s (+78.08%) | 1.903 → 2.299 | +0.396 s (+20.81%) |
| output_guardrail | 1.197 → 0.960 | -0.237 s (-19.77%) | 1.210 → 1.082 | -0.128 s (-10.59%) |
| input_guardrail | 1.104 → 1.074 | -0.030 s (-2.72%) | 1.118 → 0.999 | -0.119 s (-10.67%) |
| build_call_brief | 0.054 → 0.442 | +0.388 s (+717.72%) | 0.033 → 0.212 | +0.180 s (+551.86%) |
| persist_turn | 0.044 → 0.033 | -0.010 s (-23.53%) | 0.064 → 0.066 | +0.002 s (+2.95%) |

Planner và guardrails giảm thời gian quan sát, trong khi tools và build Brief tăng. Số bước planner trung bình Public giảm 2,43 → 2,00, Private giảm 2,14 → 2,00. Cần phân biệt số lượt vào node với số lần gọi model.

Diagnostics P1 có 7 Public và 23 Private lượt review bằng LLM, 5 Private lượt không ghi review method. Không có lượt `deterministic_price_stock`. Vì thế chưa thể quy phần planner giảm cho nhánh nhanh P1. Model events vẫn dùng DeepSeek `deepseek-flash`, không ghi provider fallback/failure trong các cohort này.

### 7.5. Call Brief và TTFT

- Call Brief mean Public tăng 1,582 → 2,926 s, Private tăng 0,592 → 1,407 s. Chỉ có 2 và 6 mẫu nạp mới tương ứng.
- Một số brief chậm có các HTTP read trong freshness/build path. Direct SQL local vẫn nhỏ. Chưa có thí nghiệm cô lập để quy toàn bộ phần tăng cho một thành phần.
- TTFT bằng Total trong các giá trị báo cáo. Chưa có bằng chứng từ smoke này về lợi ích phát nội dung sớm theo từng phần.

| Điều kiện trên smoke | Public P0 → P1 | Private P0 → P1 |
| --- | --- | --- |
| TTFT ≤ 3 s | 0/7 → 0/7 | 6/28 → 5/28 |
| Total ≤ 8 s | 4/7 → 4/7 | 20/28 → 18/28 |
| Brief ≤ 5 s, mẫu nạp mới | 2/2 → 2/2 | 6/6 → 6/6 |

P95 TTFT và Total của cả hai bộ P1 vẫn vượt ngưỡng R19. Brief nằm trong 5 s trên các mẫu đã đo. Cỡ mẫu và trạng thái unqualified chưa cho phép xác nhận KPI toàn hệ thống.

## 8. Từ bản đầu đến trạng thái hiện tại

Chỉ có 27 logical turn Private chung giữa run đầu và P1 hiện tại. Bảng này dùng HTTP cùng phía runner để tránh trộn mốc TTFT v1/v2.

| Metric | n trước/sau | Trước (s) | Sau (s) | Sau − trước |
| --- | --- | --- | --- | --- |
| HTTP mean | 27/27 | 28.639 | 8.351 | -20.288 s (-70.84%) |
| HTTP median | 27/27 | 23.308 | 6.348 | -16.960 s (-72.76%) |
| HTTP P95 | 27/27 | 54.424 | 15.689 | -38.735 s (-71.17%) |

Mức giảm cộng dồn phản ánh toàn bộ thay đổi cùng điều kiện chạy. Bằng chứng theo từng giai đoạn cho thấy database local đóng góp lớn nhất. Không phân bổ chính xác mức giảm cộng dồn cho từng patch vì chưa có ablation cùng môi trường.

## 9. Bottleneck hiện tại và cách xử lý

| Yếu tố | Bằng chứng P1 | Ảnh hưởng | Hướng xử lý |
| --- | --- | --- | --- |
| Reranker prediction | 23,295 s ở lượt Private HTTP 40,595 s, khoảng 57% thời gian lượt | Chi phối một lượt rất chậm | Profile candidate count, độ dài text, batch và CPU/thread. Đánh giá chất lượng trước khi giảm candidate hoặc bỏ rerank |
| Tool/catalog search | Tools 32,068 s và catalog search 30,180 s trong cùng lượt | Bao chứa rerank và retrieval, có span lồng nhau | Phân rã exclusive time, giảm công việc thừa sau khi xác minh |
| Supabase HTTP | 58 attempt Public, trung bình 338 ms/call. 101 attempt Private, trung bình 340 ms/call | Có thể tích lũy trong tool và Brief. Không ghi retry/backoff/error cho các attempt này | Xác minh endpoint REST trong process, HTTP connection reuse, PostgREST và Docker routing. File cấu hình local chưa chứng minh endpoint lịch sử của process |
| Planner | Khoảng 3 s/lượt riêng model ở cả hai bộ | Còn nhiều vòng model cho các lượt | Ghi lý do bỏ qua fast path. Thử bộ bổ sung có câu hỏi hợp lệ, giữ nguyên bộ chính thức |
| Input/output guardrails | Tổng trung bình khoảng 2 s/lượt | Chi phí có ý nghĩa để bảo đảm phản hồi | Giữ cổng duyệt. Đo validator deterministic đúng phạm vi và fallback model |
| Direct SQL/persistence local | SQL khoảng 0,12–0,17 s/lượt ở P1. Persist khoảng 0,03–0,07 s/lượt | Chi phí nhỏ hơn model/tool ở run hiện tại | Giữ, chỉ tối ưu khi profile xác nhận còn tác động |
| Telemetry | P0 collector microbenchmark mean 1,149 ms. P1 mean 1,168–4,661 ms với 61–301 span | Thấp trong microbenchmark, có tối ưu snapshot | Giữ span kỹ thuật. Đo riêng overhead end-to-end nếu cần |

`reranker.load` ở lượt chậm có thời gian rất nhỏ, nên chưa có cơ sở coi model loading là nguyên nhân của 23,295 s prediction. Các span tool, catalog và reranker nêu trên lồng nhau và không được cộng thành ba khoản độc lập.

## 10. Quyết định nên giữ hay điều chỉnh

| Thay đổi/yếu tố | Quyết định đề xuất | Lý do | Phần cần xác minh |
| --- | --- | --- | --- |
| Cổng phát sau output review P0.1 | Giữ | Bảo vệ tính đúng và ngăn phát nội dung bị từ chối | Regression test cả JSON/SSE, retry và fallback khi thay đổi tiếp |
| Timing protocol v2 và đồng hồ Brief P0.2 | Giữ | Định nghĩa nhất quán và đo đến nội dung/brief khả dụng | Không trộn v1/v2 để công nhận cải thiện |
| Lifecycle collector P0.3 | Giữ | Giải thích phần ngoài node, có chi phí microbenchmark thấp | Microbenchmark chưa gồm DB/network/log I/O |
| Database local | Giữ cho phát triển và benchmark local | Mức giảm quan sát lớn nhất, DB metrics hỗ trợ kết luận | Đo thêm topology triển khai dùng chung. Không suy mức giảm local thành lợi ích trên remote |
| Telemetry chi tiết P1.1 và latency reporter | Giữ | Tìm được reranker và HTTP read chậm, giữ outlier và execution thiếu | Microbenchmark đã đo. Overhead tăng thêm trên request thật chưa đo cô lập |
| Chỉ mục span con trong snapshot P1 | Giữ | Microbenchmark giảm mean 29–78% ở các mức span đã đo | Điều kiện microbenchmark riêng, chưa quy đổi thành mức giảm HTTP |
| Nhánh giá/tồn P1.2 | Giữ có điều kiện để kiểm chứng tiếp | Có thể giảm vòng model cho phạm vi hẹp. Smoke hiện tại 0 coverage | Bổ sung skip reason và kiểm tra câu thực tế. Nếu độ bao phủ thực tế thấp kéo dài, cân nhắc đơn giản hóa/loại bỏ sau đo |
| Validator mẫu P1.3 | Giữ cùng điều kiện của P1.2 | Có thể bỏ review LLM cho mẫu được kiểm tra bằng evidence mà vẫn duyệt trước phát | Đo lượt thực sự dùng mẫu, freshness và hành vi khi evidence không hợp lệ |
| Số vòng planner/model giảm trong run | Chưa coi là lợi ích đã quy nguyên nhân | Fast path chưa chạy, model có thể chọn đường khác | Lặp paired runs hoặc ablation |
| Reranker hiện tại | Giữ chức năng, ưu tiên tối ưu implementation/cấu hình | 23,295 s prediction là bottleneck rõ | So sánh retrieval/task quality khi giảm chi phí |
| Phát nội dung sớm theo phần | Đề xuất cho bước sau | TTFT hiện bằng Total, chưa có incremental delivery hiệu quả được chứng minh | Thiết kế đơn vị nội dung có thể duyệt độc lập, tránh phát ứng viên chưa duyệt. Status event không được tính thành TTFT nội dung |
| Quay lại phát ứng viên trước kiểm duyệt | Loại khỏi hướng tối ưu | Làm mất invariant đã sửa ở P0 | Chỉ phát nội dung đã qua cổng phù hợp |

## 11. Kiểm tra đã có và giới hạn

- Artifact xác minh P0 ghi 122 test liên quan, các lần recheck riêng và microbenchmark 1000 lượt, 51 span/request. Các số test không được cộng thành số test duy nhất vì có thể trùng nhau.
- Microbenchmark P0 mean 1,149 ms, P95 1,910 ms và max 3,445 ms, chưa gồm DB/network/log I/O. Mục tiêu dưới 10 ms chỉ được hỗ trợ trong phạm vi microbenchmark này.
- Microbenchmark P1 chạy 100 iteration, hai snapshot và một JSON serialization mỗi request, chưa gồm DB/network/log I/O. Bảng bên dưới so collector trước/sau tối ưu snapshot trong artifact P1. Cấu hình này khác microbenchmark P0 51 span, nên không ghép trực tiếp hai benchmark thành một mức tăng giảm.

| Span/request | Mean trước tối ưu (ms) | Mean sau tối ưu (ms) | Mean thay đổi | P95 sau (ms) | Max sau (ms) |
| --- | --- | --- | --- | --- | --- |
| 61 | 1.649 | 1.168 | −29.16% | 1.978 | 2.458 |
| 181 | 10.036 | 3.001 | −70.09% | 4.943 | 6.366 |
| 301 | 21.408 | 4.661 | −78.23% | 6.426 | 9.628 |

- Artifact P0 smoke cũ ghi coverage span cấp cao tối thiểu khoảng 99,96% cho execution completed và 0 approval-order violation trong các lượt đã kiểm. Smoke đó vẫn thiếu lượt và có lỗi export.
- Lượt implementation P1 trước đó ghi nhận 149 test liên quan đạt cùng compileall và diff-check. Đây là kết quả kiểm tra lịch sử, chưa được chạy lại trong lần tổng hợp tài liệu này.
- Cờ comparability kiểm tra protocol/config/stream/model/reference/scenario hash. Chúng chưa kiểm soát quyết định model, tài nguyên máy, Docker/network, cache và dữ liệu DB sau reset/reseed.
- Các turn trong cùng scenario phụ thuộc lịch sử nên không phải các mẫu độc lập hoàn toàn. Chưa có nhiều lần lặp để ước lượng độ biến thiên hoặc khẳng định ý nghĩa thống kê.
- Execution completed, trace hợp schema và task success là ba kết luận khác nhau. Chưa có audit extractor/chất lượng đầy đủ để công nhận KPI.

## 12. Bằng chứng và cách tái kiểm tra

Các đường dẫn `runs/` là artifact local được gitignore. Khi chia sẻ tài liệu, người nhận cần có artifact tương ứng để kiểm chứng số liệu. Tài liệu chỉ chứa số đo và nhãn kỹ thuật.

- [Yêu cầu R19 và nguồn chính thức](spec/requirements.md)
- [Định nghĩa timing và hướng dẫn chạy lại](../eval/README.md)
- [Graph và phạm vi fast path](graph_flow.md)
- [Reporter ghép cặp và công thức thống kê](../eval/latency_report.py)
- [Manifest bản đầu](../runs/latency-20261110-150452/full.run.json)
- [Diagnostics bản đầu](../runs/latency-20261110-150452/full.diagnostics.jsonl)
- [Xác minh P0 và microbenchmark](../runs/p0-server-20261110/verification-summary.json)
- [Xác minh offline P1](../runs/p1-offline-verification/verification.json)
- [Microbenchmark collector P1](../runs/p1-offline-verification/instrumentation-benchmark.json)
- [Metadata chuyển local và recovery](../runs/p0-local-compare-latest.json)
- [So sánh P1 Public](../runs/p1-local-public-20261111-024900/latency-vs-p0.json)
- [So sánh P1 Private](../runs/p1-local-private-20261111-024900/latency-vs-p0.json)
- [Diagnostics P1 Public](../runs/p1-local-public-20261111-024900/full.diagnostics.jsonl)
- [Diagnostics P1 Private](../runs/p1-local-private-20261111-024900/full.diagnostics.jsonl)

| Mốc | Public manifest | Private manifest |
| --- | --- | --- |
| P0 remote rerun | [p0-public-rerun-20261110-232848](../runs/p0-public-rerun-20261110-232848/full.run.json) | [p0-private-rerun-20261110-232848](../runs/p0-private-rerun-20261110-232848/full.run.json) |
| P0 local | [p0-local-public-20261111-004149](../runs/p0-local-public-20261111-004149/full.run.json) | [p0-local-private-20261111-004638](../runs/p0-local-private-20261111-004638/full.run.json) |
| P1 local | [p1-local-public-20261111-024900](../runs/p1-local-public-20261111-024900/full.run.json) | [p1-local-private-20261111-024900](../runs/p1-local-private-20261111-024900/full.run.json) |

Tái tạo một bảng so sánh bằng lệnh dưới đây từ repo root. Thay hai manifest để kiểm tra giai đoạn khác. Reporter từ chối đối chiếu TTFT/Total/Brief khi timing protocol khác nhau.

```powershell
.\.venv\Scripts\python.exe -X utf8 eval/latency_report.py runs/p0-private-rerun-20261110-232848/full.run.json runs/p0-local-private-20261111-004638/full.run.json --out runs/p0-local-private-20261111-004638/latency-vs-remote-recheck.json
```

## 13. Kiểm tra fast path sau khi bổ sung lý do bỏ qua

Lần kiểm tra `20261111-151347` bổ sung bộ đếm request-local `fast_path_decisions` và sửa điều kiện `pending_need`. Identity node có thể lưu chính câu hỏi hiện tại sau CRM lookup. Fast path hiện cho phép trường hợp trùng toàn bộ câu hiện tại, tiếp tục chuyển nhu cầu khác hoặc gộp từ nhiều lượt sang planner. Test graph dùng normalization và identity node thật, fixture/mock cho CRM/tool, đã xác minh cả buffered và streaming.

### 13.1. Kết quả smoke thật

| Bộ | Dự kiến | Execution trả về | Backend completed | Backend incomplete | Trace hợp schema | Fast path được duyệt |
| --- | --- | --- | --- | --- | --- | --- |
| Public | 7 | 6 | 5 | 1 | 6/6 | 0/6 |
| Private | 28 | 28 | 28 | 0 | 28/28 | 0/28 |

Public dừng lượt phụ thuộc cuối sau `SAMPLE-01 / call_2 / turn 2` gặp `planning_budget_exceeded`. Run giữ nguyên lỗi và logical key. Private hoàn tất đủ lượt. Cả hai bộ tiếp tục có `qualified_for_metrics=false`.

| Quyết định trong planner | Public, số lần | Private, số lần |
| --- | --- | --- |
| `skip.sku_unknown` | 6 | 1 |
| `skip.pending_need` | 4 | 14 |
| `skip.intent_unsupported` | 0 | 24 |
| `skip.review_retry` | 4 | 16 |
| `read` | 0 | 0 |
| `reply` | 0 | 0 |

Đây là số lần quyết định, mỗi lượt có thể vào planner nhiều lần. Private có 23 lượt thử fast path và 5 lượt kết thúc ở nhánh trực tiếp. Public có 6 lượt thử. Lý do bỏ qua là điều kiện chặn đầu tiên trong state, chưa liệt kê mọi điều kiện cùng chặn một lượt.

### 13.2. Kiểm tra phạm vi grammar và chi phí

Kiểm tra offline toàn bộ 35 câu từ run P1 trước đó, giả định identity đã giải quyết, có một SKU hợp lệ và bỏ hạn chế pending/slot, vẫn cho 7 Public và 28 Private câu `intent_unsupported`. Đây là kiểm tra parser với context giả định, không khôi phục state lịch sử hoặc đo latency hệ thống. Kết quả cho thấy sửa riêng điều kiện pending chưa tạo coverage cho grammar hiện tại trên bộ này.

Span `planning.price_stock` trong run P1 cũ chiếm trung bình 1,586 ms/lượt Public và 0,941 ms/lượt Private. Gỡ phép thử khỏi planner có dư địa tiết kiệm trực tiếp ở mức vài ms theo các mẫu đó. Chi phí bảo trì parser, nhánh state và validator cần được cân nhắc cùng độ bao phủ.

| So với P1 trước đó | Public, 6 lượt ghép cặp | Private, 28 lượt ghép cặp |
| --- | --- | --- |
| HTTP mean | 7,882 → 8,784 s | 8,156 → 7,578 s |
| HTTP P95 | 17,129 → 16,168 s | 15,689 → 16,469 s |
| Fast path được duyệt sau sửa | 0 | 0 |

Các cờ comparability đều đạt trên các cặp này. Public thiếu một lượt, có một execution incomplete. Fast path chưa phát sinh đọc hoặc câu trả lời, nên biến động latency giữa hai run chưa chứng minh hiệu quả của nhánh nhanh.

### 13.3. Đánh giá nên giữ hay bỏ

Với workload được đại diện bởi hai bộ hiện tại, đề xuất gỡ P1.2/P1.3 khỏi đường thực thi graph để giảm chi phí bảo trì. Telemetry P1.1 và cổng kiểm duyệt P0 tiếp tục có giá trị. Nếu sản phẩm cần phục vụ nhiều câu hỏi giá/tồn đơn giản một SKU, cần đo tập đại diện cho lưu lượng đó trước khi quyết định giữ fast path. Việc mở rộng parser đến yêu cầu giao hàng, đặt hàng hoặc nhiều điều kiện làm tăng phạm vi nghiệp vụ và yêu cầu kiểm chứng.

Phần triển khai trong lần này gồm diagnostics, sửa chặn nhầm pending và regression tests. Đề xuất gỡ nhánh là kết luận đánh giá cho bước tiếp theo.

- 117 test liên quan đạt ngoài sandbox. Sandbox Windows kẹt khi tạo socketpair của asyncio. Recheck hai file P1/reporter sau chỉnh bộ đếm approved đạt 63 test.
- Compileall và diff-check đạt. Unit tests dùng fixture/mock.
- [Kết quả kiểm tra và lệnh pytest](../runs/p1-fast-path-audit-20261111-151347/verification.json)
- [Audit parser offline](../runs/p1-fast-path-audit-20261111-151347/offline-audit.json)
- [Public diagnostics mới](../runs/p1-fast-path-public-20261111-151347/full.diagnostics.jsonl)
- [Private diagnostics mới](../runs/p1-fast-path-private-20261111-151347/full.diagnostics.jsonl)
- [Public so với P1](../runs/p1-fast-path-public-20261111-151347/latency-vs-p1.json)
- [Private so với P1](../runs/p1-fast-path-private-20261111-151347/latency-vs-p1.json)

## 14. Gỡ fast path và tối ưu reranker

### 14.1. Các thay đổi trong bản cuối

- Gỡ `structured_reply.py`, lời gọi nhánh giá/tồn trong planner, validator mẫu và state/counter chỉ phục vụ nhánh này. Planner chọn tool và viết phản hồi bằng model. Output guardrail review bằng model trước khi phát. Reporter tiếp tục đọc artifact fast path lịch sử.
- Reranker chọn văn bản theo thứ tự `embedding_text`, `content`, rồi biểu diễn dictionary khi thiếu văn bản. Catalog đã hydrate metadata và variant, nên chuyển cả dictionary sang chuỗi làm model phải xử lý nhiều dữ liệu ngoài nội dung ngữ nghĩa.
- Đặt `max_length=256` ở CrossEncoder. Giới hạn áp dụng cho cặp query/document dùng chấm điểm. Tool tạo kết quả từ document gốc, gồm các trường đầy đủ và score. Số candidate được chấm vẫn theo caller hiện có, ca kiểm tra thực tế có 10 candidate.
- Bản cuối dùng batch 32, CPU 4 thread theo runtime hiện có và một warm-up nhỏ. Bước thử batch 4, giới hạn thread và warm-up dài được lưu thành artifact profiling.
- Diagnostics bổ sung `reranker_metrics` với candidate count, batch size, giới hạn token, độ dài query/document theo ký tự và CPU thread. Chỉ ghi nhãn kỹ thuật và số đo. Reporter tổng hợp kích thước input và span model.

Giới hạn 256 token cắt phần input vượt ngân sách của encoder, có thể ảnh hưởng xếp hạng khi thông tin quan trọng nằm cuối văn bản. Trong ca đã đối chiếu, top-5 giữ cùng tập sản phẩm và đổi thứ tự. Chất lượng retrieval/task trên tập đầy đủ còn cần audit.

### 14.2. Profiling và quyết định cấu hình

Microbenchmark đầu dùng 5 document đã trả từ trace, cho kết quả batch 4 khả quan. Pilot hệ thống có đủ 10 candidate lại ghi `reranker.predict=65,091 s`, sau đó hết planning budget. Thử nghiệm này được giữ lại và dùng để điều chỉnh lựa chọn.

Bước đo tiếp thu đủ 10 candidate trước rerank bằng thao tác catalog read-only. Microbenchmark token limit dùng cùng checkpoint `BAAI/bge-reranker-base`, CPU 4 thread, cùng query và candidate, hai vòng đổi thứ tự các cấu hình.

| Văn bản | Token limit | Batch | Số lần | Mean (s) | Delta so baseline |
| --- | --- | --- | --- | --- | --- |
| serialized | 512 | 32 | 2 | 29.702 | +0.00% |
| semantic | 256 | 32 | 2 | 19.349 | -34.86% |
| semantic | 128 | 32 | 2 | 8.844 | -70.22% |
| semantic | 256 | 8 | 2 | 18.595 | -37.40% |

Bản cuối chọn `content` với 256 token và batch 32, giảm mean microbenchmark khoảng 34,86%. Cấu hình này dành thêm ngữ cảnh so với mức 128 đã thử. Chênh batch 8/32 nhỏ so với biến động quan sát. Giảm CPU thread có kết quả thiếu ổn định. Warm-up dài mất khoảng 17,9 s trong lần đo thử và chưa có lợi ích request được cô lập.

Microbenchmark là số đo model local trên một bộ candidate. Các số này chưa đại diện cho HTTP end-to-end hoặc chất lượng nhiệm vụ toàn hệ thống.

### 14.3. Trạng thái các run

| Run | Status | Dự kiến | Execution trả về | Backend completed | Failed theo manifest | Chưa chạy |
| --- | --- | --- | --- | --- | --- | --- |
| Pilot Public | completed | 7 | 7 | 7 | 0 | 0 |
| Pilot Private | incomplete | 28 | 21 | 20 | 1 | 7 |
| Cuối Public | completed | 7 | 7 | 7 | 0 | 0 |
| Cuối Private | incomplete | 28 | 25 | 24 | 1 | 3 |

Pilot Public có thời gian trùng với recheck test reporter nên được giữ riêng với các artifact pilot. Vòng cuối bắt đầu sau khi profiler và pytest hoàn tất.

Vòng cuối Public có 7/7 trace hợp schema. Private có 25/25 trace hợp schema, coverage 25/28. Private dừng tại `SC-052 / call_2 / turn 3`, với `planner_steps=7`, `planning_budget_exceeded`, tools 0,332 s và planner model 8,118 s. Ba lượt phụ thuộc 4–6 của call_2 được giữ là chưa chạy.

Cả hai run cuối có `qualified_for_metrics=false` và `source_tree_matches_runtime=true`. Kiểm tra thứ tự duyệt/phát có 27 phản hồi planner đã duyệt, ghi nhận 0 vi phạm thứ tự approval/first answer.

### 14.4. So với mốc P1 gần nhất `20261111-151347`

Public ghép 6 logical turn vì mốc trước chỉ có 6 lượt. Private ghép 25 vì run mới thiếu 3 lượt cuối. Thống kê giữ execution incomplete, các outlier và mọi cặp trả về. Các cờ protocol/config/stream/models/reference/scenario hashes đều đạt.

Cờ models đối chiếu metadata tên model. Tham số inference reranker 512 → 256 token là thay đổi đang được đánh giá và được ghi riêng trong diagnostics. LLM/provider tiếp tục dùng cấu hình của baseline.

| Metric (s) | Public, 6 cặp | Private, 25 cặp |
| --- | --- | --- |
| HTTP mean | 8.784 → 10.154 (+15.60%) | 7.732 → 6.829 (-11.68%) |
| HTTP p50 | 6.366 → 10.428 (+63.81%) | 5.265 → 5.880 (+11.68%) |
| HTTP p95 | 16.168 → 19.201 (+18.76%) | 16.469 → 12.687 (-22.96%) |
| TTFT mean | 8.303 → 9.987 (+20.28%) | 7.450 → 6.689 (-10.22%) |
| TTFT p50 | 6.055 → 10.277 (+69.73%) | 5.087 → 5.704 (+12.14%) |
| TTFT p95 | 16.057 → 18.972 (+18.16%) | 16.140 → 12.459 (-22.81%) |
| Total mean | 8.303 → 9.987 (+20.28%) | 7.450 → 6.689 (-10.22%) |
| Total p50 | 6.055 → 10.277 (+69.73%) | 5.087 → 5.704 (+12.14%) |
| Total p95 | 16.057 → 18.972 (+18.16%) | 16.140 → 12.459 (-22.81%) |
| Call Brief mean | 3.284 → 1.913 (-41.74%) | 0.878 → 0.493 (-43.90%) |
| Call Brief p50 | 3.284 → 1.913 (-41.74%) | 0.374 → 0.197 (-47.17%) |
| Call Brief p95 | 4.382 → 2.309 (-47.30%) | 2.278 → 1.302 (-42.87%) |

Call Brief có 2 mẫu Public và 6 mẫu Private. Public có 4 cặp nhanh hơn, 2 cặp chậm hơn. Private có 17 cặp nhanh hơn, 8 cặp chậm hơn. HTTP median Private vẫn tăng 11,68% so với mốc gần nhất.

Xét riêng 24 cặp Private ngoài lượt rerank chậm, HTTP mean là 6,174 → 5,931 s, giảm khoảng 3,93%. Thống kê chính ở bảng trên vẫn giữ đủ 25 cặp.

### 14.5. Lượt rerank tương ứng

| Chỉ số | P1 gần nhất | Bản cuối |
| --- | --- | --- |
| SC-052 / call_1 / turn 3 HTTP | 45,125 s | 28,366 s |
| reranker.predict | 27,428 s | 15,064 s |
| Delta prediction | — | -45.08% |
| Số candidate | Artifact trước thiếu số đo input | 10 |
| Token limit | 512 trong profiling baseline | 256 |
| Batch | 32 mặc định thư viện | 32 |
| CPU threads | 4 trong profiling baseline | 4 |
| Args catalog.search giữa hai run | Cùng tham số | Cùng tham số |
| Tập 5 SKU trả về giữa hai run | Cùng tập | Cùng tập |

Span `reranker.load` nhỏ trong lượt này. Mức giảm quan sát chủ yếu thuộc prediction, phù hợp với việc giảm ngân sách token và chọn văn bản ngữ nghĩa. Đây là bằng chứng của một lượt tương ứng, còn mức ổn định cần thêm lần lặp.

### 14.6. Các stage và phần thời gian tăng

| Stage mean (s) | Public, 6 cặp | Private, 25 cặp |
| --- | --- | --- |
| plan_step | 4.157 → 4.022 (-3.23%) | 2.979 → 3.117 (+4.61%) |
| planner_ms | 3.969 → 3.932 (-0.94%) | 2.841 → 3.043 (+7.09%) |
| tools | 1.258 → 1.461 (+16.08%) | 2.059 → 1.393 (-32.32%) |
| input_guardrail | 0.967 → 0.952 (-1.55%) | 1.068 → 0.966 (-9.52%) |
| output_guardrail | 0.938 → 3.220 (+243.28%) | 1.061 → 1.049 (-1.15%) |
| build_call_brief | 0.469 → 0.117 (-74.96%) | 0.055 → 0.029 (-46.88%) |
| persist_turn | 0.160 → 0.058 (-63.72%) | 0.104 → 0.051 (-50.69%) |

Public có 0 lần chạy reranker trong vòng cuối. Output guardrail mean tăng từ 0,938 lên 3,221 s, là khoản tăng lớn nhất trong các stage ghép cặp. Lượt `call_1 / turn 3` có hai span review LLM khoảng 13,118 s và 0,907 s, HTTP tổng 19,201 s. Các span cho thấy chi phí reviewer/retry chi phối phần tăng ở lượt này.

Private giảm tools mean từ 2,059 xuống 1,393 s. Planner model mean lại tăng 2,841 → 3,043 s, bù một phần mức tiết kiệm. Vì vậy, tối ưu reranker có lợi ích cục bộ rõ hơn mức giảm trung bình toàn request.

Call Brief được dựng trước planner/tools theo luồng graph, nên mức giảm Brief trong bảng cần được đọc như biến động của stage chuẩn bị lượt. Phép đo này chưa xác lập quan hệ nhân quả giữa tối ưu reranker và mức giảm Brief hoặc persistence.

### 14.7. Đối chiếu thêm mốc P1 đủ lượt `20261111-024900`

| Bộ | Cặp | Metric (s) | Mean | P95 |
| --- | --- | --- | --- | --- |
| public | 7 | HTTP | 8.123 → 10.750 (+32.33%) | 17.129 → 19.201 (+12.10%) |
| public | 7 | TTFT/Total | 7.975 → 10.581 (+32.68%) | 16.972 → 18.972 (+11.79%) |
| public | 7 | Call Brief | 2.926 → 1.913 (-34.62%) | 4.269 → 2.309 (-45.91%) |
| private | 25 | HTTP | 8.162 → 6.829 (-16.34%) | 15.689 → 12.687 (-19.13%) |
| private | 25 | TTFT/Total | 7.973 → 6.689 (-16.10%) | 15.409 → 12.459 (-19.14%) |
| private | 25 | Call Brief | 1.407 → 0.493 (-64.98%) | 4.318 → 1.302 (-69.85%) |

### 14.8. Kiểm thử, giới hạn và đánh giá giữ lại

- Bản cuối đạt 106 test liên quan, gồm telemetry, reporter, protocol, reranker, provider, API contracts, RAG pipeline và các graph regression được chọn. Compileall và diff-check đạt.
- Regression tests xác nhận câu giá/tồn đi qua planner và reviewer, cờ controlled cũ vẫn đi qua reviewer, mọi candidate được chấm, document gốc được giữ và số score được validate.
- Đề xuất giữ việc gỡ fast path vì coverage trước đó bằng 0. Giữ telemetry mới để theo dõi số candidate, kích thước input và thời gian prediction.
- Cấu hình 256 token có bằng chứng giảm chi phí model trên bộ candidate được đo và lượt SC-052 tương ứng. Chất lượng truy hồi với văn bản dài và task success toàn tập cần audit trước nghiệm thu.
- Public tăng latency, Private giảm trên 25 cặp. Mức cải thiện toàn hệ thống còn thiếu nhất quán và run mới có một execution incomplete cùng 3 lượt chưa chạy.
- P95 TTFT/Total của hai bộ vẫn vượt R19. Call Brief nằm trong 5 s trên các mẫu được đo. Các run tiếp tục phục vụ chẩn đoán.

Bằng chứng local được lưu trong `runs/` được gitignore.

- [Tổng hợp vòng cuối](../runs/p2-reranker-20261111-153627/final-summary.json)
- [Các quyết định chọn và loại cấu hình](../runs/p2-reranker-20261111-153627/decisions.json)
- [Profiling đủ 10 candidate theo token limit](../runs/p2-reranker-20261111-153627/profile-length.json)
- [Profiling thread](../runs/p2-reranker-20261111-153627/profile-threads.json)
- [Kết quả kiểm thử](../runs/p2-reranker-20261111-153627/verification.json)
- [Manifest Public cuối](../runs/p2-final-public-20261111-153627/full.run.json)
- [Manifest Private cuối](../runs/p2-final-private-20261111-153627/full.run.json)
- [So sánh Public với P1 gần nhất](../runs/p2-final-public-20261111-153627/latency-vs-latest-p1.json)
- [So sánh Private với P1 gần nhất](../runs/p2-final-private-20261111-153627/latency-vs-latest-p1.json)
- [So sánh Public với P1 đủ lượt](../runs/p2-final-public-20261111-153627/latency-vs-complete-p1.json)
- [So sánh Private với P1 đủ lượt](../runs/p2-final-private-20261111-153627/latency-vs-complete-p1.json)

## 15. Lượt đo lại reranker `20261111-170836`

### 15.1. Phạm vi và tính đối chiếu

Hai run mới là `reranker-public-20261111-170836` và `reranker-private-20261111-170836`. Đối chiếu chính dùng P1 trước tối ưu `20261111-024900`. Đối chiếu bổ sung dùng bản sau tối ưu `p2-final-*-20261111-153627` để xem biến động khi chạy lại cùng code.

Cả hai run mới có `source_tree_matches_runtime=true`. Application hash khớp bản sau tối ưu trước đó. Các cờ timing protocol/config/stream/models/reference/scenario hashes đều đạt ở cả hai nhóm đối chiếu. Cấu hình quan sát là batch 32, giới hạn 256 token và CPU 4 thread. Các cờ metadata chưa kiểm soát tải máy, cache/warm-up hoặc quyết định của model.

### 15.2. Trạng thái thực thi và kiểm tra trace

| Bộ | Status | Dự kiến | Execution trả về | Backend completed | Backend incomplete | Failed manifest | Chưa chạy |
| --- | --- | --- | --- | --- | --- | --- | --- |
| public | incomplete | 7 | 6 | 5 | 1 | 1 | 1 |
| private | completed | 28 | 28 | 28 | 0 | 0 | 0 |

Public dừng tại `SAMPLE-01 / call_2 / turn 2`, với `planning_budget_exceeded` và 7 lần vào planner. Tools của lượt đó mất 0,723 s, model planner 8,594 s. Lượt `call_2 / turn 3` được ghi là chưa chạy.

Validator xác nhận Public 6/6 dòng hợp schema, coverage 6/7. Private 28/28 dòng hợp schema và coverage đầy đủ. Có 27 phản hồi planner đã duyệt được kiểm tra thứ tự approval/first answer, ghi nhận 0 vi phạm. Diagnostics có 0 export error và 0 tool failure. Hai manifest tiếp tục có `qualified_for_metrics=false`.

### 15.3. So với P1 trước tối ưu `20261111-024900`

Public ghép 6 logical turn, Private ghép đủ 28. Mọi execution trả về trong nhóm ghép cặp được giữ, gồm lượt incomplete và các mẫu chậm. P95 dùng nearest-rank.

| Metric (s) | Public, 6 cặp | Private, 28 cặp |
| --- | --- | --- |
| HTTP mean | 7.882 → 8.367 (+6.14%) | 8.156 → 5.782 (-29.11%) |
| HTTP p50 | 6.373 → 7.372 (+15.67%) | 6.292 → 4.050 (-35.62%) |
| HTTP p95 | 17.129 → 17.273 (+0.84%) | 15.689 → 15.604 (-0.54%) |
| HTTP max | 17.129 → 17.273 (+0.84%) | 40.595 → 16.785 (-58.65%) |
| TTFT mean | 7.728 → 8.228 (+6.47%) | 7.952 → 5.641 (-29.06%) |
| TTFT p50 | 6.151 → 7.219 (+17.36%) | 6.161 → 3.950 (-35.88%) |
| TTFT p95 | 16.972 → 17.066 (+0.56%) | 15.409 → 15.389 (-0.13%) |
| TTFT max | 16.972 → 17.066 (+0.56%) | 40.213 → 16.522 (-58.91%) |
| Total mean | 7.728 → 8.228 (+6.47%) | 7.952 → 5.641 (-29.06%) |
| Total p50 | 6.151 → 7.219 (+17.36%) | 6.161 → 3.950 (-35.88%) |
| Total p95 | 16.972 → 17.066 (+0.56%) | 15.409 → 15.389 (-0.13%) |
| Total max | 16.972 → 17.066 (+0.56%) | 40.213 → 16.522 (-58.91%) |
| Call Brief mean | 2.926 → 1.444 (-50.66%) | 1.407 → 0.489 (-65.21%) |
| Call Brief p50 | 2.926 → 1.444 (-50.66%) | 0.632 → 0.115 (-81.78%) |
| Call Brief p95 | 4.269 → 1.601 (-62.50%) | 4.318 → 1.590 (-63.17%) |
| Call Brief max | 4.269 → 1.601 (-62.50%) | 4.318 → 1.590 (-63.17%) |

Call Brief có 2 mẫu Public và 6 mẫu Private. Public có 3/6 cặp nhanh hơn và 3/6 chậm hơn. Private có 21/28 cặp nhanh hơn và 7/28 chậm hơn.

HTTP mean Private giảm 2,374 s/lượt, tương đương 29,11%. Median giảm 35,62%, nhưng P95 chỉ giảm 0,54%. Max giảm 40,595 → 16,785 s. Lượt rất chậm được rút ngắn, trong khi những lượt khác quanh 14–17 s tiếp tục quyết định P95.

Xét riêng 27 cặp Private ngoài `SC-052 / call_1 / turn 3`, HTTP mean giảm 6,955 → 5,418 s, khoảng 22,09%. Đây là kiểm tra độ nhạy bổ sung. Bảng chính vẫn giữ đủ 28 lượt.

### 15.4. So với lần sau tối ưu trước đó, cùng application hash

Public ghép 6 lượt vì run mới thiếu một lượt. Private ghép 25 lượt vì bản sau tối ưu trước đó chỉ có 25 execution trả về. Ba lượt Private mới hoàn tất thêm được thể hiện trong trạng thái run và bảng P1 đầy đủ, còn nhóm đối chiếu này dùng cùng 25 logical turn.

| Metric (s) | Public, 6 cặp | Private, 25 cặp |
| --- | --- | --- |
| HTTP mean | 10.154 → 8.367 (-17.60%) | 6.829 → 6.127 (-10.27%) |
| HTTP p50 | 10.428 → 7.372 (-29.31%) | 5.880 → 4.943 (-15.94%) |
| HTTP p95 | 19.201 → 17.273 (-10.04%) | 12.687 → 15.604 (+22.99%) |
| HTTP max | 19.201 → 17.273 (-10.04%) | 28.366 → 16.785 (-40.83%) |
| TTFT/Total mean | 9.987 → 8.228 (-17.62%) | 6.689 → 5.981 (-10.59%) |
| TTFT/Total p50 | 10.277 → 7.219 (-29.76%) | 5.704 → 4.808 (-15.71%) |
| TTFT/Total p95 | 18.972 → 17.066 (-10.05%) | 12.459 → 15.389 (+23.52%) |
| TTFT/Total max | 18.972 → 17.066 (-10.05%) | 28.042 → 16.522 (-41.08%) |
| Call Brief mean | 1.913 → 1.444 (-24.53%) | 0.493 → 0.489 (-0.67%) |
| Call Brief p50 | 1.913 → 1.444 (-24.53%) | 0.197 → 0.115 (-41.66%) |
| Call Brief p95 | 2.309 → 1.601 (-30.66%) | 1.302 → 1.590 (+22.16%) |
| Call Brief max | 2.309 → 1.601 (-30.66%) | 1.302 → 1.590 (+22.16%) |

Cùng code, Public HTTP mean giảm 17,60%, Private mean giảm 10,27%. Private P95 lại tăng 22,99%. Biến động giữa các lần chạy cần được tính đến khi quy mức tăng tốc cho thay đổi code.

### 15.5. Reranker và sự khác nhau về workload

| Mốc tại SC-052 / call_1 / turn 3 | Prediction (s) | HTTP (s) |
| --- | --- | --- |
| P1 trước tối ưu | 23.295 | 40.595 |
| Sau tối ưu lần trước | 15.064 | 28.366 |
| Đo lại hiện tại | 3.346 | 15.604 |

Prediction hiện tại giảm 85.64% so với P1 trước tối ưu và 77.79% so với lần sau tối ưu trước đó. Hai lần sau tối ưu cùng ghi 10 candidate, batch 32, giới hạn 256 token, CPU 4 thread, query 28 ký tự, tổng document 6.701 ký tự và document dài nhất 1.095 ký tự.

Public lần này có hai lần rerank, khoảng 1,187 s với 6 candidate và 0,667 s với 4 candidate. Lần sau tối ưu trước đó có 0 lần rerank ở Public. Trước khi đến Private, model đã đi qua workload warm-up thực tế khác nhau. Đây là một khác biệt cần kiểm chứng bằng phép đo cold/warm có kiểm soát, cùng với tải CPU/cache và điều kiện máy.

Application hash giống nhau nhưng prediction 15,064 → 3,346 s cho thấy mức biến động đáng kể. Mức giảm HTTP Private 29,11% là kết quả quan sát của lần chạy này. Bằng chứng này hỗ trợ lợi ích của hướng tối ưu, còn tỷ lệ đóng góp riêng của thay đổi 256 token cần được đọc cùng microbenchmark có kiểm soát ở mục 14.

### 15.6. Phân rã stage so với P1 trước tối ưu

| Stage mean (s) | Public, 6 cặp | Private, 28 cặp |
| --- | --- | --- |
| plan_step | 2.936 → 4.335 (+47.69%) | 3.143 → 2.884 (-8.24%) |
| planner_ms | 2.888 → 4.260 (+47.50%) | 2.990 → 2.814 (-5.89%) |
| tools | 2.046 → 1.271 (-37.86%) | 2.299 → 0.724 (-68.53%) |
| input_guardrail | 1.097 → 0.953 (-13.12%) | 0.999 → 0.907 (-9.19%) |
| output_guardrail | 0.988 → 1.378 (+39.54%) | 1.082 → 0.964 (-10.88%) |
| build_call_brief | 0.514 → 0.100 (-80.52%) | 0.212 → 0.020 (-90.65%) |
| persist_turn | 0.035 → 0.053 (+53.62%) | 0.066 → 0.055 (-16.59%) |

Ở Private, tools mean giảm 2,299 → 0,724 s, là khoản giảm lớn nhất trong các stage. Planner, input review và output review cũng giảm. Mức cải thiện của 27 lượt ngoài ca rerank cho thấy nhiều stage/workload cùng biến động trong run.

Ở Public, planner tăng 2,936 → 4,336 s và output guardrail tăng 0,988 → 1,378 s, bù mức giảm tools 2,046 → 1,271 s và build Brief 0,514 → 0,100 s. Public còn một execution hết planning budget, nên cần đọc latency cùng trạng thái thực thi.

Call Brief được dựng trước planner/tools. Mức giảm Brief chưa xác lập tác động trực tiếp của tối ưu reranker. Tương tự, thay đổi thời gian DB/persistence giữa các run cần được đọc theo span tương ứng.

### 15.7. Các lượt chậm hiện tại và đánh giá

- `SC-050 / call_1 / turn 1` có HTTP 16,785 s, planner 9,085 s và output guardrail 3,978 s.
- `SC-052 / call_1 / turn 3` có HTTP 15,604 s, tools 8,347 s, trong đó reranker prediction 3,346 s, planner 5,188 s.
- `SC-050 / call_2 / turn 4` có HTTP 13,980 s, planner 10,290 s và output guardrail 2,053 s.
- Các stage cha chứa thời gian con. Số prediction nằm trong tools và được giữ riêng khi đánh giá bottleneck.

Lần đo lại củng cố kết quả Private cải thiện mean/median/max so với P1, trong khi P95 còn quanh 15–16 s. Public vẫn chậm hơn P1 trên nhóm 6 cặp và tiếp tục gặp planning budget. Việc gỡ fast path và cấu hình reranker có bằng chứng ở các mục trước, còn lợi ích tổng thể cần được kiểm chứng qua nhiều lần chạy cùng điều kiện.

P95 TTFT/Total Public khoảng 17,066 s, Private khoảng 15,389 s, tiếp tục vượt ngưỡng R19. Call Brief nằm trong 5 s trên 2 mẫu Public và 6 mẫu Private. Execution completed, trace hợp schema và task success vẫn là ba kết luận riêng.

### 15.8. Bằng chứng

Trong lần tổng hợp này, các JSON so với P1 sẵn có đã được kiểm tra lại bằng reporter hiện tại. Bổ sung JSON so với lần sau tối ưu trước đó và chạy validator trace. Artifact local nằm trong `runs/` được gitignore.

- [Manifest Public mới](../runs/reranker-public-20261111-170836/full.run.json)
- [Manifest Private mới](../runs/reranker-private-20261111-170836/full.run.json)
- [Public so với P1 trước tối ưu](../runs/reranker-public-20261111-170836/latency-vs-p1.json)
- [Private so với P1 trước tối ưu](../runs/reranker-private-20261111-170836/latency-vs-p1.json)
- [Public so với lần sau tối ưu trước đó](../runs/reranker-public-20261111-170836/latency-vs-previous-reranker.json)
- [Private so với lần sau tối ưu trước đó](../runs/reranker-private-20261111-170836/latency-vs-previous-reranker.json)
- [Diagnostics Public](../runs/reranker-public-20261111-170836/full.diagnostics.jsonl)
- [Diagnostics Private](../runs/reranker-private-20261111-170836/full.diagnostics.jsonl)

## 16. So sánh no-reranker `20261111-191102` với reranker `20261111-170836`

### 16.1. Mốc so sánh và thay đổi được quan sát

Mốc chính có reranker là `reranker-public/private-20261111-170836`, phiên bản đã tối ưu 256 token. Mốc mới là `no-reranker-public/private-20261111-191102`. Bảng phụ ở cuối đối chiếu P1 `20261111-024900` để thể hiện đường phát triển từ reranker trước tối ưu.

Code hiện tại đã gỡ model reranker và warm-up khỏi backend. Với truy vấn catalog rộng, hệ thống lấy kết quả hybrid dense Gemini + sparse BM25S theo RRF, hydrate/lọc bằng dữ liệu Supabase, rồi lấy tối đa 5 item theo thứ tự đó. Trạng thái thực tế được xác nhận bằng 0 span `rerank*` trong cả hai run mới. Mốc trước có 2 prediction Public và 1 prediction Private.

Cả sáu cờ comparability đều đạt trên nhóm ghép cặp. Hai backend có `source_tree_matches_runtime=true`, application hash khác nhau giữa hai implementation. Cờ models hiện so sánh metadata LLM/embedding. Trạng thái reranker được kiểm chứng riêng bằng code và span. Quyết định của model, tải máy và cache/warm-up vẫn có thể biến động giữa hai run.

### 16.2. Execution, lỗi và coverage

| Bộ | Phiên bản | Status | Dự kiến | Execution trả về | Backend completed | Backend incomplete | Failed manifest | Chưa chạy |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| public | Có reranker | incomplete | 7 | 6 | 5 | 1 | 1 | 1 |
| public | No reranker | incomplete | 7 | 6 | 5 | 1 | 1 | 1 |
| private | Có reranker | completed | 28 | 28 | 28 | 0 | 0 | 0 |
| private | No reranker | incomplete | 28 | 24 | 22 | 2 | 2 | 4 |

No-reranker Public dừng tại `SAMPLE-01 / call_2 / turn 2`, `planning_budget_exceeded`, 7 lần vào planner, HTTP 13,687 s. Lượt cuối call_2 được ghi là chưa chạy.

No-reranker Private có hai execution `planning_budget_exceeded`, đều 7 lần vào planner.

- `SC-050 / call_2 / turn 3` có HTTP 10,218 s, planner model 7,810 s, tools 0,348 s.
- `SC-052 / call_2 / turn 3` có HTTP 9,829 s, planner model 6,359 s, tools 0,132 s.

Bốn lượt Private chưa chạy là `SC-050 / call_2 / turn 4` và `SC-052 / call_2 / turn 4–6`. Validator xác nhận 6 Public và 24 Private dòng hợp schema, với coverage lần lượt 6/7 và 24/28. Diagnostics có 0 tool failure và 0 export error. Kiểm tra 20 phản hồi planner đã duyệt ghi nhận 0 vi phạm thứ tự approval/first answer. Hai run mới tiếp tục có `qualified_for_metrics=false`.

### 16.3. Latency chính trên cùng logical turn

Public ghép 6 lượt, Private ghép 24. Thống kê giữ mọi execution trả về trong nhóm ghép cặp, gồm incomplete và outlier. P95 dùng nearest-rank.

| Metric (s) | Public, 6 cặp | Private, 24 cặp |
| --- | --- | --- |
| HTTP mean | 8.367 → 8.505 (+1.65%) | 5.800 → 6.789 (+17.05%) |
| HTTP p50 | 7.372 → 9.236 (+25.29%) | 4.329 → 5.963 (+37.73%) |
| HTTP p95 | 17.273 → 13.687 (-20.76%) | 15.604 → 14.602 (-6.42%) |
| HTTP max | 17.273 → 13.687 (-20.76%) | 16.785 → 15.758 (-6.12%) |
| TTFT mean | 8.228 → 8.382 (+1.88%) | 5.657 → 6.664 (+17.79%) |
| TTFT p50 | 7.219 → 9.087 (+25.88%) | 4.221 → 5.760 (+36.45%) |
| TTFT p95 | 17.066 → 13.641 (-20.07%) | 15.389 → 14.405 (-6.40%) |
| TTFT max | 17.066 → 13.641 (-20.07%) | 16.522 → 15.576 (-5.72%) |
| Total mean | 8.228 → 8.382 (+1.88%) | 5.657 → 6.664 (+17.79%) |
| Total p50 | 7.219 → 9.087 (+25.88%) | 4.221 → 5.760 (+36.45%) |
| Total p95 | 17.066 → 13.641 (-20.07%) | 15.389 → 14.405 (-6.40%) |
| Total max | 17.066 → 13.641 (-20.07%) | 16.522 → 15.576 (-5.72%) |
| Call Brief mean | 1.444 → 1.742 (+20.62%) | 0.489 → 0.559 (+14.31%) |
| Call Brief p50 | 1.444 → 1.742 (+20.62%) | 0.115 → 0.231 (+100.24%) |
| Call Brief p95 | 1.601 → 1.860 (+16.15%) | 1.590 → 1.585 (-0.32%) |
| Call Brief max | 1.601 → 1.860 (+16.15%) | 1.590 → 1.585 (-0.32%) |

Call Brief có 2 mẫu Public và 6 mẫu Private. Public có 3/6 lượt nhanh hơn và 3/6 chậm hơn. Private có 10/24 lượt nhanh hơn và 14/24 chậm hơn.

HTTP mean Public tăng 0,138 s/lượt, tương đương 1,65%. Private tăng 0,989 s/lượt, tương đương 17,05%. Median tăng ở cả hai bộ. P95 giảm 20,76% Public và 6,42% Private, nên phân bố thời gian hiện có kết quả khác nhau giữa mean/median và tail.

### 16.4. Công việc được giảm và công việc tăng thêm

| Stage mean (s) | Public, 6 cặp | Private, 24 cặp |
| --- | --- | --- |
| plan_step | 4.335 → 4.467 (+3.04%) | 2.801 → 3.358 (+19.91%) |
| planner_ms | 4.260 → 4.401 (+3.31%) | 2.730 → 3.299 (+20.85%) |
| tools | 1.271 → 1.003 (-21.06%) | 0.834 → 0.652 (-21.78%) |
| input_guardrail | 0.953 → 1.080 (+13.32%) | 0.903 → 0.888 (-1.69%) |
| output_guardrail | 1.378 → 1.593 (+15.61%) | 0.956 → 1.534 (+60.45%) |
| build_call_brief | 0.100 → 0.099 (-1.33%) | 0.023 → 0.034 (+49.36%) |
| persist_turn | 0.053 → 0.043 (-18.87%) | 0.057 → 0.055 (-4.86%) |

Bảng stage tính trên cùng nhóm logical turn. Các mục `before.spans` và `after.spans` trong JSON reporter tổng hợp toàn bộ execution của từng run theo định nghĩa của reporter. Span cha chứa thời gian con, các tool có thể chạy song song.

Tổng prediction được ghi nhận ở baseline là 1,853 s Public và 3,346 s Private. Chia cho số lượt ghép cặp tương ứng là 0,309 s/lượt và 0,139 s/lượt. Đây là lượng thời gian model đã được loại khỏi workload cũ, còn mức giảm wall-clock phụ thuộc đường thực thi và phần chạy song song.

Public tools mean giảm 1,271 → 1,003 s. Planner tăng 4,336 → 4,467 s, input guardrail tăng 0,953 → 1,080 s và output guardrail tăng 1,378 → 1,593 s, bù phần tiết kiệm tools.

Private tools mean giảm 0,834 → 0,652 s. Planner tăng 2,801 → 3,358 s, output guardrail tăng 0,956 → 1,534 s. Hai khoản tăng này lớn hơn phần tools đã giảm.

| Độ đo workload | Public, 6 cặp | Private, 24 cặp |
| --- | --- | --- |
| Số lượt vào planner trung bình | 2.833 → 3.000 (+5.88%) | 1.917 → 2.417 (+26.09%) |
| Số tool thực thi trung bình | 5.333 → 5.500 (+3.12%) | 1.583 → 1.625 (+2.63%) |
| Số lượt có retry_node | 2 → 2 | 4 → 9 |
| Số lần reranker.predict | 2 → 0 | 1 → 0 |

Provider events trên nhóm ghép cặp ghi DeepSeek `deepseek-flash`, 0 fallback ở cả hai phiên bản. Public có 22 → 23 event succeeded. Private có 70 succeeded và 1 failed ở baseline, 80 succeeded ở no-reranker. Số event được ghi cần được đọc theo phạm vi instrumentation của provider, cùng số bước planner và retry.

Call Brief xảy ra trước planner/tools. Thời gian Brief tăng chưa xác lập tác động trực tiếp của việc bỏ reranker.

### 16.5. Ca SC-052 / call_1 / turn 3

| Độ đo | Có reranker → no-reranker |
| --- | --- |
| HTTP (s) | 15.604 → 14.602 (-6.42%) |
| tools (s) | 8.347 → 5.077 (-39.18%) |
| plan_step (s) | 5.188 → 6.732 (+29.76%) |
| planner_ms (s) | 5.050 → 6.556 (+29.82%) |
| output_guardrail (s) | 0.848 → 1.707 (+101.30%) |
| reranker.predict | 3,346 s → 0 lần gọi |

Args `catalog.search` của ca này giống nhau. Hai phiên bản trả cùng tập 5 SKU và đổi thứ tự. Tools giảm khoảng 3,270 s, phù hợp với phần prediction được gỡ. Planner và review lại tăng, nên HTTP chỉ giảm khoảng 1,002 s, tương đương 6,42%.

Ở Public `SAMPLE-01 / call_1 / turn 1`, hai tool call có cùng args nhưng top-5 chỉ giao nhau 4/5 item và thứ tự thay đổi. Đây là bằng chứng shortlist chịu tác động của việc chuyển về thứ tự RRF. Độ liên quan và task success cần ground truth/audit để kết luận chất lượng tăng hoặc giảm.

### 16.6. Kiểm tra độ nhạy theo trạng thái completed

Bảng chính tiếp tục giữ mọi execution trả về. Xét riêng các cặp mà cả hai backend đều `completed` cho kết quả sau.

| Bộ | Cặp completed ở hai phía | HTTP mean (s) |
| --- | --- | --- |
| public | 5 | 7.682 → 7.468 (-2.78%) |
| private | 22 | 5.538 → 6.495 (+17.28%) |

Ở Public, lượt incomplete chậm hơn làm thay đổi dấu của mean khi tính đủ nhóm 6 lượt. Ở Private, mean vẫn tăng khoảng 17,28% trong 22 cặp completed, nên phần tăng quan sát còn hiện diện ngoài hai lượt lỗi.

### 16.7. Đối chiếu xa hơn với P1 trước tối ưu reranker

Mốc `20261111-024900` có reranker trước tối ưu 256 token. So sánh này phản ánh các thay đổi tích lũy qua nhiều giai đoạn, còn bảng chính ở mục 16.3 thể hiện tác động quan sát khi đi từ phiên bản reranker tối ưu gần nhất sang no-reranker.

| Bộ | Cặp | HTTP mean (s) | HTTP P95 (s) |
| --- | --- | --- | --- |
| public | 6 | 7.882 → 8.505 (+7.90%) | 17.129 → 13.687 (-20.09%) |
| private | 24 | 7.875 → 6.789 (-13.79%) | 15.689 → 14.602 (-6.93%) |

### 16.8. Đánh giá

- Bỏ reranker giảm chi phí tools và công việc CPU prediction trong các lượt có dùng model này. Trong ca SC-052 tương ứng, endpoint nhanh hơn khoảng 1 s.
- HTTP mean/median của no-reranker tăng so với phiên bản reranker tối ưu gần nhất. Private có nhiều lượt retry hơn, hai execution incomplete và bốn lượt phụ thuộc chưa chạy. Lợi ích cục bộ của retrieval cần được cân đối với đường xử lý planner/reviewer và độ đầy đủ execution.
- P95 giảm ở hai bộ nhưng vẫn vượt ngưỡng R19. TTFT/Total P95 khoảng 13,641 s Public và 14,405 s Private. Call Brief nằm trong 5 s trên các mẫu 2 Public và 6 Private.
- Với mục tiêu giảm HTTP mean/median trên workload hiện tại, bản reranker 256 token là baseline có kết quả tốt hơn ở lần so sánh này. Cần kiểm tra thêm ablation cùng điều kiện và chất lượng shortlist trước khi chốt phương án loại reranker.
- Trace hợp schema, execution completed và task success được giữ thành các kết luận riêng. Startup/RAM chưa có số đo trong các artifact latency này.

### 16.9. Bằng chứng

Lần tổng hợp này dùng reporter hiện có, chạy validator và bổ sung báo cáo JSON vào thư mục run. Các artifact local nằm trong `runs/` được gitignore.

- [Manifest có reranker Public](../runs/reranker-public-20261111-170836/full.run.json)
- [Manifest có reranker Private](../runs/reranker-private-20261111-170836/full.run.json)
- [Manifest no-reranker Public](../runs/no-reranker-public-20261111-191102/full.run.json)
- [Manifest no-reranker Private](../runs/no-reranker-private-20261111-191102/full.run.json)
- [So sánh Public với reranker gần nhất](../runs/no-reranker-public-20261111-191102/latency-vs-reranker.json)
- [So sánh Private với reranker gần nhất](../runs/no-reranker-private-20261111-191102/latency-vs-reranker.json)
- [Public so với P1 trước tối ưu](../runs/no-reranker-public-20261111-191102/latency-vs-initial-p1.json)
- [Private so với P1 trước tối ưu](../runs/no-reranker-private-20261111-191102/latency-vs-initial-p1.json)
- [Diagnostics no-reranker Public](../runs/no-reranker-public-20261111-191102/full.diagnostics.jsonl)
- [Diagnostics no-reranker Private](../runs/no-reranker-private-20261111-191102/full.diagnostics.jsonl)
