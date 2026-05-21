/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Claude-like dark theme
        background: "#0f0f0f",
        surface: "#1a1a1a",
        surfaceRaised: "#242424",
        surfaceHigh: "#2e2e2e",
        border: "#3a3a3a",
        borderBright: "#4a4a4a",
        text: "#f5f5f5",
        textMuted: "#a0a0a0",
        textFaint: "#666666",
        orange: "#f97316",
        orangeBright: "#fb923c",
        orangeDim: "#ea580c",
        accent: "#f97316",
        amber: "#f59e0b",
        success: "#22c55e",
        error: "#ef4444",
        warning: "#eab308",
        info: "#3b82f6",
      },
      boxShadow: {
        glow: "0 0 30px rgba(249, 115, 22, 0.15)",
        card: "0 4px 24px rgba(0, 0, 0, 0.4)",
        elevated: "0 8px 32px rgba(0, 0, 0, 0.5)",
      },
      fontFamily: {
        sans: ['"Geist Sans"', '"SF Pro Display"', '"Inter"', 'sans-serif'],
        mono: ['"Geist Mono"', '"SF Mono"', '"Fira Code"', 'monospace'],
      },
      borderRadius: {
        xl: "12px",
        "2xl": "16px",
        "3xl": "24px",
      },
    }
  },
  plugins: []
}
