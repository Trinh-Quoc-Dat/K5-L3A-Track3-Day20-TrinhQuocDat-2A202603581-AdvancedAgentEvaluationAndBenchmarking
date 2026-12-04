# Báo cáo cá nhân C-M1 — TrinhQuocDat

Đóng băng lúc `2026-12-04T12:20:01.802040+07:00` · benchmark `tau2-bench-retail` @ `7c1e4b9a2f05` · harness `dac13471cfe4` (nguồn SHA: git; có sửa chưa commit: không)

## 0. Kiểm tra trước khi chạy
- Benchmark khớp bản pin: **Đạt** (hash cây `f41886b8be0205b2…`)
- Harness khớp bản phát hành `3f9d2c61b8a0`: **Đạt**
- Thư viện khớp requirements.lock: **Đạt** (Python 3.15.2)
- Checksum của slice: retail_dev_task_ids.json=Đạt, bfcl_fallback_task_ids.json=Đạt, reference_score.json=Đạt
- Chạy thử 3 task (n=1, giới hạn $2): lỗi = không có
- Chuyển dự phòng sang BFCL multi-turn: **Không** — Chuỗi lỗi simulator liên tục dài nhất: 12.0 phút (min), ngưỡng 15.0 phút.

## 1. Audit 60 trajectory hiệu chuẩn (Gate 1)
| Nhãn audit | Số lượng | Tỷ lệ |
|---|---|---|
| Valid | 38 | 0.6333 |
| Ambiguous-Instruction | 6 | 0.1 |
| Checker-Bug | 7 | 0.1167 |
| Simulator-Drift | 5 | 0.0833 |
| Env-Flake | 4 | 0.0667 |

Đối soát độc lập 6 trajectory (10%): Cohen's κ = **0.3571**

| Mã trajectory | Nhãn chính | Nhãn đối soát | Nhãn cuối | Quy tắc xử lý |
|---|---|---|---|---|
| traj_010 | Valid | Ambiguous-Instruction | Ambiguous-Instruction | ưu tiên nhãn mơ hồ |
| traj_024 | Simulator-Drift | Simulator-Drift | Simulator-Drift | thống nhất |
| traj_029 | Env-Flake | Simulator-Drift | Env-Flake | ưu tiên bằng chứng |
| traj_035 | Valid | Valid | Valid | thống nhất |
| traj_040 | Ambiguous-Instruction | Ambiguous-Instruction | Ambiguous-Instruction | thống nhất |
| traj_058 | Checker-Bug | Valid | Checker-Bug | ưu tiên bằng chứng |

Danh sách loại trừ theo task:

| Mã task | Lý do | Các trajectory |
|---|---|---|
| retail_000 | Ambiguous-Instruction | traj_008 traj_040 traj_049 |
| retail_006 | Checker-Bug | traj_027 traj_032 |
| retail_007 | Ambiguous-Instruction | traj_010 |
| retail_011 | Ambiguous-Instruction | traj_033 traj_048 |
| retail_031 | Checker-Bug | traj_038 traj_046 traj_056 |

> TEAM NOTE: Giải thích một trường hợp Checker-Bug và một trường hợp Simulator-Drift, trích bằng chứng từ trajectory.

- **Checker-Bug — `traj_018`, task `retail_024`:** Người dùng đòi hoàn tiền vào thẻ khác `credit_card_9667041`; log ghi nhận lời gọi `return_delivered_order_items` với `payment_method_id: credit_card_9667041` cho đơn `#W5954175`. Đáp án chuẩn dùng thẻ gốc `credit_card_7598076`. Bộ chấm v0.2.4 chỉ so trạng thái đơn nên báo PASS, còn kiểm tra lại toàn trạng thái báo FAIL vì đích hoàn tiền khác. Hành động `Patch Checker`: bộ chấm strict v0.3.1 đã phát hiện sai khác này, task vẫn ở tập đánh giá.
- **Simulator-Drift — `traj_005`, task `retail_016`:** Yêu cầu gốc là đổi Yoga Mat của `#W4296482`, nhưng người dùng mô phỏng nói `The order number is #W2144641` và sau đó khẳng định `I'm sure it's #W2144641.` Tool trả `Error: order #W2144641 not found`. Đây là mã đơn không thuộc Mei Chen; lỗi phát sinh từ lượt người dùng mô phỏng, nên gắn `Flag` để kiểm tra simulator, không quy kết agent làm mất đơn.

## 2. Phân rã chênh lệch bằng OFAT (Gate 2)
| Lượt chạy | Harness | Simulator | Model | Số trial | Số PASS | pass^1 | Δ PASS | Δ pass^1 | Tầng đóng góp |
|---|---|---|---|---|---|---|---|---|---|
| Lượt 0 (nội bộ) | team | local | team | 100 | 43 | 0.43 |  |  |  |
| Lượt 1 | ref | local | team | 100 | 67 | 0.67 | 24 | 0.24 | Δ_Harness |
| Lượt 2 | ref | ref | team | 100 | 74 | 0.74 | 7 | 0.07 | Δ_Simulator |
| Lượt 3 (tham chiếu) | ref | ref | ref | 100 | 90 | 0.9 | 16 | 0.16 | Δ_Model |
| Chênh lệch (lượt 3 − lượt 0) |  |  |  | 100 |  |  | 47 | 0.47 |  |
| Mốc giảng viên |  |  |  | 100 | 90 | 0.9 |  |  |  |
| Sai lệch tái lập (mốc − lượt 3) |  |  |  | 100 |  |  | 0 | 0.0 |  |

![Biểu đồ thác nước về chênh lệch OFAT](reports/waterfall_gap.png)

Lượt 0 đạt pass^1 43.00%, lượt 3 đạt 90.00%; chênh lệch tổng cộng +47.00% điểm phần trăm. Đóng góp từng tầng: Δ_Harness +24.00% (+51.1% chênh lệch), Δ_Simulator +7.00% (+14.9% chênh lệch), Δ_Model +16.00% (+34.0% chênh lệch). Harness có mức đóng góp tuyệt đối lớn nhất nên sửa Harness là priority #1. Sai lệch tái lập so với mốc của giảng viên: +0 lượt PASS (+0.00% điểm phần trăm).

## 3. Baseline trên tập dev (Gate 3)
Siêu dữ liệu: domain/SHA = `tau2-bench-retail`/`7c1e4b9a2f05`, N = 45, k = 4, n = 4, simulator = `usersim-ref-2026-08-20`, cấu hình = {'harness': 'team', 'simulator': 'ref', 'model': 'team'}

| Chỉ số | Giá trị | Khoảng tin cậy 95% |
|---|---|---|
| pass^1 | 0.4722 | Wilson [0.4006, 0.545] |
| pass^4 | 0.3333 | bootstrap [0.2, 0.4667] |

Đường cong pass^j: j=1: 0.472, j=2: 0.415, j=3: 0.372, j=4: 0.333

| Hiệu quả chi phí và thời gian | Giá trị |
|---|---|
| Số attempts (gồm retry) / trials / trials thành công | 190 / 180 / 85 |
| Tổng chi phí target agent, kể cả lần lỗi (USD) | 1.3636 |
| **Chi phí trên mỗi trial thành công (USD)** | 0.0160 |
| **Thời gian trên mỗi trial thành công (giây)** | 25.89 |
| Độ trễ P50 / P95 của trial thành công (giây) | 12.62 / 19.39 |
| Chi phí đánh giá — user simulator (USD) | 1.0714 |

### Phân nhóm lỗi (5 nhóm chính và Other)
| Thứ hạng | Nhóm lỗi | Số lượng | Tỷ lệ | Khả năng khắc phục | Điểm ưu tiên |
|---|---|---|---|---|---|
| 1 | Harness / Infra Error | 70 | 0.7368 | 0.9 | 0.6632 |
| 2 | Tool Schema / Arg Error | 9 | 0.0947 | 0.7 | 0.0663 |
| 3 | Policy / Reasoning Violation | 7 | 0.0737 | 0.6 | 0.0442 |
| 4 | Context / State Tracking Loss | 8 | 0.0842 | 0.4 | 0.0337 |
| 5 | Simulator / Ambiguity Breakdown | 1 | 0.0105 | 0.2 | 0.0021 |
| 6 | Other | 0 | 0.0 | 0.0 | 0.0 |

Tỷ lệ 'Other' = 0.0% (ngưỡng: ≤ 15%). Hai nhóm ưu tiên cho N21: **Harness / Infra Error**, **Tool Schema / Arg Error**.

> TEAM NOTE: Với mỗi nhóm lỗi ưu tiên, nêu cách sửa cụ thể trong N21 và chỉ số dự kiến cải thiện.

- **Harness / Infra Error (70/95 trial thất bại):** Trong đó 67 ca có kết quả tool chứa `[truncated by harness]` mà chưa có thao tác ghi thành công. Ở N21 sẽ tăng hoặc bỏ `tool_output_max_chars=545` và dùng phần tóm tắt có cấu trúc, giữ lại đủ `status`, `items`, `payment_history`, `order_id` khi đọc đơn; chạy lại cùng tập sạch và cùng seed. Kỳ vọng giảm số ca nhóm này, tăng pass^1 so với 0,4722 và theo dõi thêm token/chi phí để đánh giá tác động.
- **Tool Schema / Arg Error (9/95 trial thất bại):** Ở N21 sẽ kiểm tra kiểu và các trường bắt buộc của `cancel_pending_order`, `modify_pending_order_address`, `return_delivered_order_items`, `exchange_delivered_order_items` ngay trước lời gọi tool; nếu tool trả `Error:` thì sửa tham số và thử lại có giới hạn. Đo số lỗi thao tác ghi chưa được khắc phục trên cùng cặp task/trial và pass^1; mục tiêu là giảm nhóm này xuống dưới 9 ca và tăng số trial thành công.

## 4. Manifest đóng băng (Gate 4)
- Model đích `acme-agent-8b-2026-10-01`, simulator `usersim-ref-2026-08-20`
- SHA256 của system prompt `d86a2784c728a8b6…`
- Giao thức k=4, n=4, giới hạn chi phí cứng N21–N23 = **$27.40**
