package me.shind0.carrotweb;

import android.content.Context;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Addresses on the Wi-Fi or hotspot of this Android device where a vehicle can answer. */
final class LocalDevices {
  static final class Target {
    final String address; final DeviceProbe probe;
    Target(String address, DeviceProbe probe) { this.address = address; this.probe = probe; }
  }
  /** The caller closes every probe that was added to the list. */
  static List<Target> targets(Context context, String preferred, List<DeviceProbe> probes) {
    LinkedHashMap<String,Target> out = new LinkedHashMap<>();
    ConnectivityManager manager = (ConnectivityManager)context.getSystemService(Context.CONNECTIVITY_SERVICE);
    try {
      for (Network network : manager.getAllNetworks()) {
        NetworkCapabilities caps = manager.getNetworkCapabilities(network); LinkProperties props = manager.getLinkProperties(network);
        if (caps == null || props == null || !caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) || caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) continue;
        DeviceProbe probe = new DeviceProbe(url -> (HttpURLConnection)network.openConnection(url)); probes.add(probe);
        for (LinkAddress address : props.getLinkAddresses()) if (address.getAddress() instanceof Inet4Address) append(out,address.getAddress().getHostAddress(),address.getPrefixLength(),preferred,probe);
      }
      // A phone hosting a hotspot has no Wi-Fi client Network for its AP interface.
      for (NetworkInterface iface : Collections.list(NetworkInterface.getNetworkInterfaces())) {
        if (!iface.isUp() || iface.isLoopback() || !iface.getName().matches("(?i)(wlan|wifi|swlan|ap|softap|eth).*")) continue;
        DeviceProbe probe = new DeviceProbe(url -> (HttpURLConnection)url.openConnection()); probes.add(probe);
        for (InterfaceAddress address : iface.getInterfaceAddresses()) if (address.getAddress() instanceof Inet4Address) append(out,address.getAddress().getHostAddress(),address.getNetworkPrefixLength(),preferred,probe);
      }
    } catch (Exception ignored) {}
    return new ArrayList<>(out.values());
  }
  private static void append(Map<String,Target> out,String self,int prefix,String preferred,DeviceProbe probe) {
    for (String ip : DiscoveryPolicy.targets(self,prefix,preferred)) if (!out.containsKey(ip)) out.put(ip,new Target(ip,probe));
  }
  private LocalDevices() {}
}
