/** @type {import('next').NextConfig} */
const nextConfig = {
  // Lets the ML AI Code preview address load dev scripts (otherwise pages never become interactive).
  allowedDevOrigins: ["*.vercel.run", "*.p3.mlaiworld.com"],
};

export default nextConfig;
