/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: 'class',
  content: [
    './static/index.html',
    './static/app.js',
    './static/js/**/*.js',
  ],
  safelist: [
    {
      pattern: /^(?:bg|text|border)-(?:brand-(?:50|100|200|500|600|700|800|900)|electric-(?:amber|yellow|cyan))$/,
    },
  ],
  theme: {
    extend: {
      colors: {
        brand: {
          50: '#eff6ff',
          100: '#dbeafe',
          200: '#bfdbfe',
          500: '#3b82f6',
          600: '#2563eb',
          700: '#1d4ed8',
          800: '#1e40af',
          900: '#1e3a8a',
        },
        electric: {
          amber: '#f59e0b',
          yellow: '#eab308',
          cyan: '#06b6d4',
        },
      },
    },
  },
  plugins: [],
};
