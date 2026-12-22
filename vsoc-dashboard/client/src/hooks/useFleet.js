import { useState, useEffect, useCallback, useRef } from 'react';
import { Client } from '@stomp/stompjs';
import SockJS from 'sockjs-client/dist/sockjs';
import { apiService } from '../services/api';
import { useAuth } from '../context/AuthContext';

const WS_URL = import.meta.env.VITE_WS_URL || 'http://localhost:8081/ws';

/** Loads authenticated fleet state and subscribes to fleet changes. */
export function useFleet() {
  const { token } = useAuth();
  const [vehicles, setVehicles] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [connected, setConnected] = useState(false);
  const [events, setEvents] = useState([]);
  const clientRef = useRef(null);
  const requestSequenceRef = useRef(0);

  const fetchVehicles = useCallback(async (confirmedVehicle = null) => {
    if (!token) return [];
    const requestSequence = ++requestSequenceRef.current;
    try {
      setLoading(true);
      const data = await apiService.fetchVehicles();
      const refreshedVehicles = confirmedVehicle && !data.some(item => item.id === confirmedVehicle.id)
        ? [...data, confirmedVehicle]
        : data;
      if (requestSequence === requestSequenceRef.current) {
        setVehicles(refreshedVehicles);
        setError(null);
      }
      return refreshedVehicles;
    } catch (err) {
      if (requestSequence === requestSequenceRef.current) setError(err.message);
      return [];
    } finally {
      if (requestSequence === requestSequenceRef.current) setLoading(false);
    }
  }, [token]);

  const addEvent = useCallback((type, vehicleId, timestamp) => {
    setEvents(prev => [{ id: Date.now(), type, vehicleId, timestamp }, ...prev].slice(0, 50));
  }, []);

  const handleWebSocketEvent = useCallback((event) => {
    const { type, vehicle, vehicleId, timestamp } = event;
    setVehicles(prev => {
      switch (type) {
        case 'CREATED':
          return vehicle && !prev.some(item => item.id === vehicle.id) ? [...prev, vehicle] : prev;
        case 'DELETED':
          return prev.filter(item => item.id !== vehicleId);
        case 'STATUS_CHANGED':
          return prev.map(item => item.id === vehicle?.id ? vehicle : item);
        default:
          return prev;
      }
    });
    addEvent(type, vehicleId || vehicle?.id, timestamp);
  }, [addEvent]);

  const addVehicle = useCallback(async (vehicle) => {
    setVehicles(prev => prev.some(item => item.id === vehicle.id)
      ? prev.map(item => item.id === vehicle.id ? vehicle : item)
      : [...prev, vehicle]);
    await fetchVehicles(vehicle);
  }, [fetchVehicles]);

  useEffect(() => {
    if (!token) {
      setConnected(false);
      clientRef.current = null;
      return undefined;
    }

    const client = new Client({
      webSocketFactory: () => new SockJS(`${WS_URL}?token=${token}`),
      reconnectDelay: 5000,
      heartbeatIncoming: 10000,
      heartbeatOutgoing: 10000,
      onConnect: () => {
        setConnected(true);
        client.subscribe('/topic/fleet', message => {
          try {
            handleWebSocketEvent(JSON.parse(message.body));
          } catch (err) {
            console.error('Failed to parse WebSocket message:', err);
          }
        });
      },
      onDisconnect: () => setConnected(false),
      onStompError: frame => {
        console.error('STOMP error:', frame.headers?.message);
        setConnected(false);
      },
    });

    clientRef.current = client;
    client.activate();
    return () => {
      client.deactivate();
      if (clientRef.current === client) clientRef.current = null;
    };
  }, [token, handleWebSocketEvent]);

  useEffect(() => {
    if (!token) {
      requestSequenceRef.current += 1;
      setVehicles([]);
      setEvents([]);
      setError(null);
      setLoading(false);
      return;
    }
    fetchVehicles();
  }, [fetchVehicles, token]);

  return { vehicles, loading, error, connected, events, refetch: fetchVehicles, addVehicle };
}
