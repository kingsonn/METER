/** @type {import('next').NextConfig} */
const nextConfig = {
  // Lets the ML AI Code preview address load dev scripts (otherwise pages never become interactive).
  allowedDevOrigins: ["127.0.0.1", "*.vercel.run", "*.p3.mlaiworld.com"],
  // This container reports 16 CPUs but caps memory at 8 GB. One static-generation
  // worker per CPU exhausts it: the export dies with spawn ENOMEM, or throws
  // "no direct app page entry found for /_not-found" when workers collide.
  experimental: { cpus: 2 },
};

export default nextConfig;
