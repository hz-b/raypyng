import matplotlib.pyplot as plt
import numpy as np

from raypyng.vls_grating import calculate_vls_coeff
from raypyng.vls_grating import cff_for_fixed_focus

##############################################################
# M1 Toroid

source_vls_distance_m = 27.3  # m
vls_image_distance_m = 11.5  # m
grating_lpmm = 500  # lines per mm
energies = np.arange(100, 2300, 5)


# VLS 1 - center 1500 eV, range 500-2500 eV, cff=1.6
# print("\nVLS1 Toroid: center 1500 eV, range 500-2500 eV, cff=1.6")
vls1_toroid = calculate_vls_coeff(
                    alpha_g_deg=88.6813317059, 
                    beta_g_deg=87.889839987,
                    N0_lpm=500,  # lines per mm
                    m=1, en_eV=1500,
                    source_vls_distance=10000000000,
                    vls_image_distance=vls_image_distance_m,
                    verbose=False)

# VLS 2 - center 2500 eV, range 2000-3000 eV, cff=1.6
# print("\nVLS2 Toroid: center 2500 eV, range 2000-3000 eV, cff=1.6")
vls2_toroid = calculate_vls_coeff(
                    alpha_g_deg=88.9785036522, 
                    beta_g_deg=88.3654707262,
                    N0_lpm=500,  # lines per mm
                    m=1, en_eV=2500,
                    source_vls_distance=10000000000,
                    vls_image_distance=vls_image_distance_m,
                    verbose=False)

###############################################################
# M1 cylinder

# VLS 1 - center 1500 eV, range 500-2500 eV, cff=1.6
# print("\nVLS1 Cylinder: center 1500 eV, range 500-2500 eV, cff=1.6")
vls1_cylinder = calculate_vls_coeff(
                    alpha_g_deg=88.6813317059, 
                    beta_g_deg=87.889839987,
                    N0_lpm=500,  # lines per mm
                    m=1, en_eV=1500,
                    source_vls_distance=source_vls_distance_m,
                    vls_image_distance=vls_image_distance_m,
                    verbose=False)

# VLS 2 - center 2500 eV, range 2000-3000 eV, cff=1.6
# print("\nVLS2 Cylinder: center 2500 eV, range 2000-3000 eV, cff=1.6")
vls2_cylinder = calculate_vls_coeff(
                    alpha_g_deg=88.385086925, 
                    beta_g_deg=88.3654707262,
                    N0_lpm=500,  # lines per mm
                    m=1, en_eV=2500,
                    source_vls_distance=source_vls_distance_m,
                    vls_image_distance=vls_image_distance_m,
                    verbose=False)


# 1800 l/mm
vls1_toroid_cff = []
vls2_toroid_cff = []
vls1_cylinder_cff = []
vls2_cylinder_cff = []



for energy in energies:
    vls1_toroid_cff.append(cff_for_fixed_focus(
        B2=vls1_toroid[0],
        en_eV=energy,
        N0_lpmm=grating_lpmm,
        source_vls_distance_m=10000000000,
        vls_image_distance_m=vls_image_distance_m,
        r_override=0,
        verbose=False,
        ))
    
    vls2_toroid_cff.append(cff_for_fixed_focus(
        B2=vls2_toroid[0],
        en_eV=energy,
        N0_lpmm=grating_lpmm,
        source_vls_distance_m=1000000000,
        vls_image_distance_m=vls_image_distance_m,
        r_override=0,
        verbose=False,
        ))

    vls1_cylinder_cff.append(cff_for_fixed_focus(
        B2=vls1_cylinder[0],
        en_eV=energy,
        N0_lpmm=grating_lpmm,
        source_vls_distance_m=source_vls_distance_m,
        vls_image_distance_m=vls_image_distance_m,
        verbose=False,
        ))
    vls2_cylinder_cff.append(cff_for_fixed_focus(
        B2=vls2_cylinder[0],
        en_eV=energy,
        N0_lpmm=grating_lpmm,
        source_vls_distance_m=source_vls_distance_m,
        vls_image_distance_m=vls_image_distance_m,
        verbose=False,
        ))
    
fig, axs = plt.subplots(2,2, figsize=(12, 8))

# vls1 toroid
ax1 = axs[0,0]
ax1.plot(energies, vls1_toroid_cff,linestyle='solid', label='vls1 toroid (en=1500eV)')
ax1.set_xlabel('Photon Energy [eV]')
ax1.set_ylabel('cff')
ax1.set_title('VLS1 Toroid')
ax1.grid(False)
ax1.ticklabel_format(axis='y', style='plain', useOffset=False)


# vls2 toroid
ax2 = axs[0,1]
ax2.plot(energies, vls2_toroid_cff,linestyle='solid', label='vls2 toroid (en=2500eV)')
ax2.set_xlabel('Photon Energy [eV]')
ax2.set_ylabel('cff')
ax2.set_title('VLS2 Toroid')
ax2.grid(False)
ax2.ticklabel_format(axis='y', style='plain', useOffset=False)


# vls1 cylinder
ax3 = axs[1,0]
ax3.plot(energies, vls1_cylinder_cff,linestyle='solid', label='vls1 cylinder (en=1500eV)')
ax3.set_xlabel('Photon Energy [eV]')
ax3.set_ylabel('cff')
ax3.set_title('VLS1 Cylinder')
ax3.grid(False)
ax3.ticklabel_format(axis='y', style='plain', useOffset=False)


# vls2 cylinder
ax4 = axs[1,1]
ax4.plot(energies, vls2_cylinder_cff,linestyle='solid', label='vls2 cylinder (en=2500eV)')
ax4.set_xlabel('Photon Energy [eV]')
ax4.set_ylabel('vls 2 cff')
ax4.set_title('VLS2 Cylinder')
ax4.grid(False)
ax4.ticklabel_format(axis='y', style='plain', useOffset=False)


plt.tight_layout()
plt.savefig('plot/vls_cff_vs_energy.png')
plt.close()