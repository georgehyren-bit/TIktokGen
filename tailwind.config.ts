import type { Config } from 'tailwindcss';

const config: Config = {
  darkMode: 'class',
  content: ['./src/**/*.{js,ts,jsx,tsx,mdx}'],
  theme: {
    extend: {
      colors: {
        bg: {
          900: '#0b0f17',
          800: '#0f172a',
          700: '#111c33'
        }
      }
    }
  },
  plugins: []
};

export default config;
