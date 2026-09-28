import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'Global Macro Trading Terminal & Observatory',
  description:
    'Institutional macroeconomic trading workstation with automated endogenous scoring, macro regime classification, exogenous FX drivers, and Kelly position sizing.'
};

export default function RootLayout({
  children
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
