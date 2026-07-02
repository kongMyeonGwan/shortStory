/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        'bg-primary': '#07070d',
        'bg-secondary': '#0f0f1a',
        'bg-card': 'rgba(14, 14, 28, 0.72)',
        'bg-card-hover': 'rgba(22, 22, 44, 0.82)',
        'bg-glass': 'rgba(255, 255, 255, 0.04)',
        'bg-glass-hover': 'rgba(255, 255, 255, 0.08)',
        'bg-glass-active': 'rgba(255, 255, 255, 0.12)',
        'txt': '#f0f0f5',
        'txt-secondary': '#8e8eaa',
        'txt-muted': '#50506a',
        'accent': '#6c5ce7',
        'accent-light': '#a29bfe',
        'accent-sky': '#74b9ff',
        'accent-glow': 'rgba(108, 92, 231, 0.30)',
        'ok': '#00cec9',
        'warn': '#feca57',
        'err': '#ff6b6b',
        'border-subtle': 'rgba(255, 255, 255, 0.06)',
        'border-glow': 'rgba(108, 92, 231, 0.45)',
      },
      fontFamily: {
        sans: ['Inter', 'ui-sans-serif', 'system-ui', '-apple-system', 'sans-serif'],
      },
    },
  },
  plugins: [],
}
