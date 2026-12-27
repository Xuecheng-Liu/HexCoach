import { toastMessage } from "../../state/store";

export function Toast() {
  const msg = toastMessage.value;
  if (!msg) return null;
  return (
    <div class="toast" id="toastBox">
      {msg}
    </div>
  );
}
