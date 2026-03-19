import "./globals.css";

export const metadata = {
  title: "Cooking Engine — Dashboard",
  description:
    "Real-time monitoring and control for the automated cooking engine. View live cook sessions, manage recipes, track inventory, and review cook history.",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
