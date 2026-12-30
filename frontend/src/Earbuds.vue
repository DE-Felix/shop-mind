<template>
  <!-- 用同一组曲线绘制高光、耳帽和金属接缝，随屏幕宽度等比缩放。 -->
  <svg viewBox="0 0 340 220" fill="none" aria-hidden="true" class="buds">
    <defs>
      <linearGradient id="shell" x1="0" y1="0" x2="0.94" y2=".25">
        <stop stop-color="#95b3bb"/><stop offset=".13" stop-color="#fbffff"/>
        <stop offset=".47" stop-color="white"/><stop offset=".8" stop-color="#c6d6dc"/><stop offset="1" stop-color="#8aa1a7"/>
      </linearGradient>
      <radialGradient id="cap" cx=".35" cy=".22" r=".85">
        <stop stop-color="#fff"/><stop offset=".43" stop-color="#f7fbff"/>
        <stop offset=".72" stop-color="#c3d3dd"/><stop offset=".94" stop-color="#849ba5"/><stop offset="1" stop-color="#c2d4da"/>
      </radialGradient>
      <pattern id="holes" width="3" height="3" patternUnits="userSpaceOnUse">
        <rect width="3" height="3" fill="#13232e"/><circle r=".7" cx="1" cy="1" fill="#506374"/>
      </pattern>
      <!-- 这里定义一只耳机的局部坐标和材质，后面的 use 通过不同变换绘制两只耳机。 -->
      <g id="bud">
        <path d="M-19-11 Q-20-35 8-31Q37-29 35 0L31 95 Q31 113 13 113Q-5 113-5 96L-6 24Z" fill="url(#shell)"/>
        <path d="M-4 98 Q12 105 31 98" stroke="#6c8590" stroke-width="2"/>
        <ellipse cx="-42" cy="-2" rx="23" ry="26" fill="url(#cap)"/>
        <ellipse cx="-53" cy="0" rx="10" ry="16" fill="url(#holes)" stroke="#899ba1" stroke-width="3"/>
        <path d="M-41-4 Q-40-40 -2-39 C34-38 47-4 28 19 C13 37-11 32-27 22 Q-42 15-41-4" fill="url(#cap)"/>
        <rect x="-14" y="-24" width="29" height="9" rx="4.5" fill="url(#holes)" transform="rotate(-9)"/>
        <circle cx="7" cy="46" r="2.6" fill="#263f4c"/>
        <path d="M-31-21Q-22-34-9-33" stroke="#fff" stroke-width="3" stroke-linecap="round"/>
      </g>
    </defs>
    <use href="#bud" transform="translate(103 68) rotate(26) scale(-.85 .85)"/>
    <use href="#bud" transform="translate(237 78) rotate(-28)"/>
  </svg>
</template>
