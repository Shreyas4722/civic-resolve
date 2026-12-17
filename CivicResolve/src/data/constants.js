import taxonomy from './taxonomy.json';

// BBMP's 40 complaint categories and 11 departments. taxonomy.json is a copy of
// backend/app/data/bbmp/taxonomy.json; a backend test checks the two are identical.
export const TAXONOMY = taxonomy;

// Department name -> colour. Categories use their department's colour on maps and
// charts: 40 different colours could not be told apart.
export const DEPT_COLOR = Object.fromEntries(taxonomy.departments.map((d) => [d.name, d.color]));

export const DEPTS = taxonomy.departments.map((d) => d.name);

// Category name -> [department, colour]
export const CATS = Object.fromEntries(
  taxonomy.categories.map((c) => [c.name, [c.department, DEPT_COLOR[c.department]]])
);

// [[department, [category names]], ...] for grouped pickers
export const CATS_BY_DEPT = DEPTS.map((d) => [
  d,
  taxonomy.categories.filter((c) => c.department === d).map((c) => c.name),
]);

// The colour for an incident's dot or bar, from its category or department.
export const colorFor = (incident) =>
  CATS[incident.cat ?? incident.category]?.[1] ||
  DEPT_COLOR[incident.dept ?? incident.department] ||
  '#0f766e';

export const OFFS = [
  'Rahul Verma',
  'Priya Nair',
  'Imran Sheikh',
  'Anita Rao',
];

export const STAT = [
  'Pending',
  'Assigned',
  'In Progress',
  'Resolved',
  'Closed',
];

export const PRI = ['Low', 'Medium', 'High', 'Critical'];

export const STEPS = [
  'Reported',
  'Classified',
  'Assigned',
  'Dispatched',
  'In Progress',
  'Resolved',
];

export const SI = {
  Pending: 2,
  Assigned: 4,
  'In Progress': 5,
  Resolved: 6,
  Closed: 6,
};

export const CL = {
  Pending: ['#e5e7eb', '#374151'],
  Assigned: ['#dbeafe', '#1e40af'],
  'In Progress': ['#fef3c7', '#92400e'],
  Resolved: ['#dcfce7', '#166534'],
  Closed: ['#e2e8f0', '#334155'],
  Critical: ['#fee2e2', '#991b1b'],
  High: ['#ffedd5', '#9a3412'],
  Medium: ['#fef9c3', '#854d0e'],
  Low: ['#f1f5f9', '#475569'],
};

export const NAV = {
  citizen: [
    ['dashboard', 'Dashboard', 'home'],
    ['report', 'Report Issue', 'plus'],
    ['reports', 'My Reports', 'list'],
    ['map', 'Map', 'pin'],
    ['assistant', 'AI Assistant', 'bot'],
    ['notifications', 'Notifications', 'bell'],
    ['profile', 'Profile', 'user'],
  ],
  authority: [
    ['overview', 'Overview', 'grid'],
    ['incidents', 'Incidents', 'list'],
    ['map', 'Map', 'pin'],
    ['departments', 'Departments', 'bld'],
    ['officers', 'Field Officers', 'users'],
    ['analytics', 'Analytics', 'chart'],
    ['notifications', 'Notifications', 'bell'],
    ['settings', 'Settings', 'gear'],
  ],
};
