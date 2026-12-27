import { useEffect } from "preact/hooks";
import {
  aiModalOpen,
  disposeDashboard,
  initDashboard,
  pickerMode,
  uploadScreenshotFile,
} from "../state/store";
import { AiSettingsModal } from "./components/AiSettingsModal";
import { AugmentArena } from "./components/AugmentArena";
import { BenchPanel } from "./components/BenchPanel";
import { ControlStrip } from "./components/ControlStrip";
import { ItemAdvisor } from "./components/ItemAdvisor";
import { PickerModal } from "./components/PickerModal";
import { TeamCompGrid } from "./components/TeamCompGrid";
import { Toast } from "./components/Toast";
import { TopPools } from "./components/TopPools";
import { Topbar } from "./components/Topbar";

export function App() {
  useEffect(() => {
    void initDashboard();

    const onPaste = (e: ClipboardEvent) => {
      const items = e.clipboardData?.items || [];
      for (const item of items) {
        if (item.type.startsWith("image/")) {
          void uploadScreenshotFile(item.getAsFile());
          break;
        }
      }
    };

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        pickerMode.value = null;
        aiModalOpen.value = false;
      }
    };

    window.addEventListener("paste", onPaste);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("paste", onPaste);
      window.removeEventListener("keydown", onKeyDown);
      disposeDashboard();
    };
  }, []);

  return (
    <div class="app-shell">
      <Topbar />
      <ControlStrip />
      <BenchPanel />
      <section class="main-cockpit">
        <div class="cockpit-left">
          <AugmentArena />
          <TeamCompGrid />
        </div>
        <ItemAdvisor />
      </section>
      <TopPools />
      <PickerModal />
      <AiSettingsModal />
      <Toast />
    </div>
  );
}
