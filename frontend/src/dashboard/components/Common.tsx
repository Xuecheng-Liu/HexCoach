import type { ItemIconMeta, VoiceInfo } from "../../api/types";

export function VoiceAvatar({ voice, className }: { voice?: VoiceInfo | null; className: string }) {
  if (voice?.avatar) {
    return <img class={className} src={voice.avatar} alt={voice.name || ""} loading="lazy" />;
  }
  return <span class={`${className} voice-avatar-fallback`}>{voice?.badge || "🌐"}</span>;
}

export function ItemIcon({ item, className = "item-icon" }: { item: ItemIconMeta; className?: string }) {
  const src = item.icon || item.fallback_icon || "";
  const fb = item.fallback_icon || "";
  return (
    <img
      class={className}
      src={src}
      alt={item.display_name || item.name_cn || ""}
      title={item.display_name || item.name_cn || item.id}
      onError={(e) => {
        const img = e.currentTarget;
        if (fb && img.src !== fb) {
          img.src = fb;
        } else {
          img.style.visibility = "hidden";
        }
      }}
    />
  );
}
