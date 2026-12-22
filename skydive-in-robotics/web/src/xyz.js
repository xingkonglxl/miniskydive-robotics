// Shared by the single-arm and dual-arm Cartesian controls.
window.parseXYZ = function (text) {
  const parts = text.normalize('NFKC').trim().replaceAll('−', '-').split(/\s*,\s*|\s+/);
  if (parts.length !== 3 || parts.includes('')) throw new Error('请按 X Y Z 输入三个数值');
  return parts.map((part) => {
    const value = Number(part);
    if (!/^[+-]?(?:\d+\.?\d*|\.\d+)$/.test(part) || !Number.isFinite(value))
      throw new Error('请输入有效数字');
    return value;
  });
};
