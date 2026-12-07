import { useState } from "react";

import { useApi } from "../api/ApiContext";
import { initials } from "../lib/format";

interface AvatarProps {
  user: { id: string; name: string; has_avatar?: boolean; avatar_version?: number | null };
  size?: number;
}

/** User icon, or their initials when there is no icon or it fails to load. */
export function Avatar({ user, size = 32 }: AvatarProps) {
  const api = useApi();
  const [failed, setFailed] = useState(false);
  const src = user.has_avatar ? api.avatarUrl(user.id, user.avatar_version ?? null) : null;
  const style = { width: size, height: size, fontSize: Math.round(size * 0.4) };
  if (src && !failed) {
    return <img className="avatar" src={src} alt="" width={size} height={size} style={style} onError={() => setFailed(true)} />;
  }
  return (
    <span className="avatar avatar--initials" style={style} aria-hidden="true">
      {initials(user.name)}
    </span>
  );
}
