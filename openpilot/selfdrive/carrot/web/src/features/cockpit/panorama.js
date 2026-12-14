export const PANORAMA_MEDIA = '(min-width: 900px) and (min-height: 340px) and (min-aspect-ratio: 3/2), (min-width: 740px) and (min-height: 300px) and (min-aspect-ratio: 2/1)';

export function clusterChoice(saved, wide) {
  if (saved === 'standard' || saved === 'kia') return saved;
  return wide ? 'kia' : 'standard';
}

export function cockpitPanes(panel, wide) {
  const split = wide && (panel === 'vision' || panel === 'navigation');
  return {split, map:split || panel === 'navigation', content:split || panel !== 'navigation'};
}

const electricCars = new Set(['ev3','ev5','ev6','ev9','ioniq5','ioniq5n','ioniq6','model3','modely','inster']);

export function tractionBatteryPercent(car, vehicle, stamp, now) {
  if (vehicle?.identitySource !== 'CarName' || !electricCars.has(vehicle.id)) return null;
  if (!car?.canValid || car.canTimeout || car._sourceInvalid || !Number.isFinite(stamp) || !Number.isFinite(now) ||
      now < stamp || now - stamp > 500) return null;
  // The shared field can also hold fuel; zero is the default for an unavailable gauge.
  const level = car.fuelGauge;
  return Number.isFinite(level) && level > 0 && level <= 1 ? Math.round(level * 100) : null;
}
