import Link from "next/link";

export function Brand() {
  return (
    <Link href="/" className="brand" aria-label="LockOffer 首页">
      <svg width="37" height="37" viewBox="0 0 40 40" fill="none" aria-hidden="true">
        <path d="M2 11 38 3 24 37l-6-16Z" fill="#0f3d3e" />
        <path d="M2 11 38 3 15 17Z" fill="#17a591" />
        <path d="M15 17 38 3 18 21l-5 9Z" fill="#76cdbc" />
        <path d="M13 30 18 21l2 5Z" fill="#e5a042" />
      </svg>
      LockOffer
    </Link>
  );
}

function ridge(y: number, amp: number, phase: number) {
  let points = "M0 560 ";
  for (let i = 0; i <= 160; i++) {
    const x = i * 6;
    const height =
      y +
      amp *
        (Math.sin(i / 19 + phase) +
          0.35 * Math.sin(i / 6 + phase) +
          0.12 * Math.sin(i / 1.9) +
          0.06 * Math.cos(i * 19));
    points += "L" + x + " " + Math.round(height);
  }
  return points + "L960 560Z";
}

export function Flight() {
  return (
    <svg
      viewBox="0 0 960 560"
      preserveAspectRatio="xMidYMid slice"
      aria-hidden="true"
      className="flight"
    >
      <defs>
        <linearGradient id="sky" x1="0" x2="0.2" y2="1">
          <stop stopColor="#c4e4dd" />
          <stop offset=".72" stopColor="#ffefd2" />
        </linearGradient>
        <linearGradient id="sun" x2="0" y2="1">
          <stop stopColor="#ffb259" />
          <stop offset="1" stopColor="#ffda8d" />
        </linearGradient>
        <linearGradient id="wing" x2=".7" y2="1">
          <stop stopColor="#fffef2" />
          <stop offset="1" stopColor="#d2e9e2" />
        </linearGradient>
        <filter id="grain">
          <feTurbulence type="fractalNoise" baseFrequency=".72" numOctaves="3" stitchTiles="stitch" />
        </filter>
        <filter id="planeShadow" x="-.3" y="-.3" width="1.6" height="1.8">
          <feDropShadow dx="1" dy="18" stdDeviation="13" floodOpacity=".16" floodColor="#143f38" />
        </filter>
      </defs>
      <path fill="url(#sky)" d="M0 0H960V560H0z" />
      <circle cx="650" cy="224" r="146" fill="url(#sun)" />
      <g fill="none" stroke="#fffff6" strokeWidth="1" opacity=".85">
        {[169, 210, 270].map((r) => (
          <circle key={r} cx="650" cy="224" r={r} />
        ))}
      </g>
      <g fill="#fffde8" opacity=".7">
        <path d="M128 166q18-15 71-9 26-30 76-10 26-1 48 13l96 6zM682 235q37-10 66-8 46-26 93-5 38-3 61 13zM467 304q23-9 38-5 22-12 56 5z" />
      </g>
      {["#bfd4c3", "#97c3b4", "#63a89c", "#337f78", "#175c5a", "#103f42"].map((color, i) => (
        <path key={color} d={ridge(332 + i * 40, 35 + i * 4, i * 1.32)} fill={color} />
      ))}
      <path
        d="M0 515C275 530 255 290 144 344S180 547 434 282"
        fill="none"
        stroke="#fffde9"
        strokeWidth="3.5"
        strokeDasharray="8 12"
        strokeLinecap="round"
      />
      <g fill="none" stroke="#235b59" strokeWidth="3" strokeLinecap="round">
        <path d="M800 124q8-4 14 3 4-11 14-12M837 95q4-3 10 2 4-8 9-8M317 91q6-4 10 3 5-6 12-6" />
      </g>
      <path
        d="M0 0H960V560H0z"
        filter="url(#grain)"
        opacity=".11"
        style={{ mixBlendMode: "multiply" }}
      />
      <g filter="url(#planeShadow)" className="glider">
        <path d="M207 184 746 86 392 243Z" fill="#fdfdf4" />
        <path d="M392 243 746 86 381 346Z" fill="#90bfb5" />
        <path d="M381 346 461 236 746 86Z" fill="#265d5d" />
        <path d="M435 257 746 86 559 362Z" fill="url(#wing)" />
        <path d="M559 362 746 86 545 350Z" fill="#fffffb" opacity=".72" />
      </g>
    </svg>
  );
}
