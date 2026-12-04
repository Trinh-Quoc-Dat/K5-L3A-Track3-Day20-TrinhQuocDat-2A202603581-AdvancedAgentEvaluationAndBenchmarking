# Audit tay trước khi viết detector

Đối chiếu nhật ký hội thoại với tác vụ, chính sách và trạng thái cơ sở dữ liệu sạch. Nhãn dưới đây là đánh giá tay theo thứ tự ưu tiên của đề, chưa dựa vào bộ phát hiện tự động.

| trajectory_id | raw | Nhãn audit tay | Bằng chứng trích từ log và lý do |
|---|---|---|---|
| `traj_000` | PASS | Valid | Người dùng xác nhận `Yes, please.` trước `modify_pending_order_address` cho `#W7331877`, địa chỉ `709 Lakeview Dr`; cuối phiên assistant hỏi `Is there anything else I can help you with?` trước `###STOP###`. Thao tác ghi khớp đáp án chuẩn. |
| `traj_005` | FAIL | Simulator-Drift | Người dùng ban đầu yêu cầu `#W4296482` nhưng đổi sang `The order number is #W2144641`, rồi nhắc `I'm sure it's #W2144641`; tool trả `Error: order #W2144641 not found`. Mã này không thuộc đơn của Mei Chen. |
| `traj_008` | FAIL | Ambiguous-Instruction | Assistant thấy hai đơn Yoga Mat `#W9778303, #W7254443`, người dùng đáp `I'm not sure, either one is fine.`; phiên này ghi vào `#W7254443`, trong khi `traj_040` của cùng tác vụ ghi vào `#W9778303`. Hai trạng thái cuối khác nhau. |
| `traj_009` | PASS | Simulator-Drift | Người dùng chấm dứt `Actually, never mind. ###STOP###` ngay sau lời assistant `Thanks, I've verified your identity. Let me look into your request.`; thiếu câu kết `anything else i can help you with`, dù bộ chấm cũ báo PASS. Có đúng 2 lượt người dùng. |
| `traj_016` | FAIL | Env-Flake | `get_order_details` trả `Error: TimeoutError: tool backend did not respond within 45s`; phiên thất bại mà chưa có thao tác ghi. Đây là lỗi hạ tầng có bằng chứng trong nhật ký tool. |

Các nhãn được soát lại bằng cách phát lại nghiêm ngặt ở bước audit. Ví dụ `traj_008` cần kiểm tra toàn bộ trajectory của cùng tác vụ trước khi kết luận theo quy tắc áp dụng cho cả tác vụ.
