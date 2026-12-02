"use client";

import { MapContainer, TileLayer } from "react-leaflet";

export default function CountyMap() {
  return (
    <MapContainer
      center={[34.0522, -118.2437]}
      zoom={9}
      minZoom={7}
      scrollWheelZoom
      className="county-map"
      aria-label="Interactive map centered on Los Angeles County"
    >
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
    </MapContainer>
  );
}
