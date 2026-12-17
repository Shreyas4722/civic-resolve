import React from 'react';
import { DEPT_COLOR } from '../../data/constants.js';

// Dots are coloured by department (each category takes its department's colour).

export const MapLegend = () => {
  return (
    <div className="flex flex-wrap gap-3 mut" style={{ fontSize: 12 }}>
      {Object.entries(DEPT_COLOR).map(([k, color]) => (
        <span key={k} className="flex items-center gap-1">
          <i
            style={{
              width: 9,
              height: 9,
              borderRadius: 9,
              background: color,
              display: 'inline-block',
            }}
          />
          {k}
        </span>
      ))}
    </div>
  );
};

export default MapLegend;
