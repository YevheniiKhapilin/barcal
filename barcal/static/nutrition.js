export function portion(per100g, grams) {
  const factor = grams / 100;
  return Object.fromEntries(Object.entries(per100g).map(([key, value]) => [key, value * factor]));
}

export function goalProgress(kcal, target) {
  // Use the same precision as the displayed calorie count.
  const tenths = Math.round(kcal * 10);
  return {
    percent: Math.floor(tenths * 10 / target),
    left: (target * 10 - tenths) / 10,
  };
}
